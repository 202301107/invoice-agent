"""Check what each candidate model can do: strict extraction, a tool call, and two calls at once.

Makes 4 small API requests per model.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor

from openai import APIError, RateLimitError

from invoice_agent.llm import LLM, Reply

INVOICE = """Tax Invoice
Banyan Test Traders
Inv No: BT/0417    Dated 03-Nov-26
20 x Steel rod 12mm @ 450.00 = 9,000.00
GST 18%: 1,620.00
Total payable: Rs 10,620.00"""

# The invoice has no PO number, so a good model returns null and does not invent one.
EXPECTED = {
    "vendor_name": "Banyan Test Traders",
    "invoice_number": "BT/0417",
    "invoice_date": "2026-11-03",
    "po_number": None,
    "total": "10620.00",
}
# Format rules go in the prompt because not every model is shown the schema's descriptions.
EXTRACTION_PROMPT = f"""Extract the fields from this invoice.
Write invoice_date as YYYY-MM-DD. Write total with digits and a decimal point only.
Use null for po_number if the invoice does not show one.

{INVOICE}"""
SCHEMA = {
    "type": "object",
    "properties": {
        "vendor_name": {"type": "string"},
        "invoice_number": {"type": "string"},
        "invoice_date": {"type": "string"},
        "po_number": {"type": ["string", "null"]},
        "total": {"type": "string"},
    },
    "required": list(EXPECTED),
    "additionalProperties": False,
}

TOOL = {
    "type": "function",
    "function": {
        "name": "get_goods_receipts",
        "description": "List what was delivered for one purchase order.",
        "parameters": {
            "type": "object",
            "properties": {"po_id": {"type": "string"}},
            "required": ["po_id"],
            "additionalProperties": False,
        },
    },
}


def ask(llm: LLM, model: str, messages: list[dict], **options) -> Reply:
    """Send one request. If the provider says to slow down, wait as told and send it again."""
    for _ in range(3):
        try:
            return llm.chat(model, messages, **options)
        except RateLimitError as error:
            time.sleep(float(error.response.headers.get("retry-after", 20)) + 1)
    return llm.chat(model, messages, **options)


def describe(reply: Reply) -> str:
    return (
        f"{reply.input_tokens} in ({reply.cached_tokens} cached), "
        f"{reply.output_tokens} out, {reply.seconds:.1f}s"
    )


def check_extraction(llm: LLM, model: str) -> str:
    messages = [{"role": "user", "content": EXTRACTION_PROMPT}]
    reply = ask(llm, model, messages, schema=SCHEMA)
    got = json.loads(reply.text)
    wrong = {k: got.get(k) for k, v in EXPECTED.items() if got.get(k) != v}
    return f"{'WRONG FIELDS ' + str(wrong) if wrong else 'PASS'} | {describe(reply)}"


def check_tool_call(llm: LLM, model: str) -> str:
    """One full round trip: the model calls the tool, we answer, it uses the answer."""
    messages = [{"role": "user", "content": "How many steel rods were delivered for PO-1001?"}]
    first = ask(llm, model, messages, tools=[TOOL])
    if len(first.tool_calls) != 1:
        return f"FAIL: expected 1 tool call, got {len(first.tool_calls)}"
    call = first.tool_calls[0]
    if call.name != "get_goods_receipts" or json.loads(call.arguments) != {"po_id": "PO-1001"}:
        return f"FAIL: wrong call {call.name}({call.arguments})"

    messages += [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": call.id,
            "content": '{"item": "Steel rod 12mm", "received": 17}',
        },
    ]
    second = ask(llm, model, messages, tools=[TOOL])
    used_answer = "17" in (second.text or "")
    return f"{'PASS' if used_answer else 'FAIL: ignored the tool result'} | {describe(second)}"


def check_two_calls(llm: LLM, model: str) -> str:
    question = "How many steel rods were delivered for PO-1001, and how many for PO-1002?"
    reply = ask(llm, model, [{"role": "user", "content": question}], tools=[TOOL])
    return f"{len(reply.tool_calls)} call(s) in one reply | {describe(reply)}"


def check_model(llm: LLM, model: str) -> str:
    lines = [model]
    for name, check in [
        ("strict extraction", check_extraction),
        ("tool round trip", check_tool_call),
        ("two tools at once", check_two_calls),
    ]:
        try:
            result = check(llm, model)
        except APIError as error:
            result = f"API ERROR {type(error).__name__}: {error.message}"
        lines.append(f"  {name}: {result}")
    return "\n".join(lines)


def main() -> None:
    llm = LLM()
    settings = llm.settings
    models = list(dict.fromkeys(settings.extraction_candidates + settings.agent_candidates))
    print(f"Provider: {settings.provider}, reasoning effort: {settings.reasoning_effort}")
    # Each model has its own rate limit, so the models can be checked at the same time.
    with ThreadPoolExecutor() as pool:
        for report in pool.map(lambda model: check_model(llm, model), models):
            print(f"\n{report}")


if __name__ == "__main__":
    main()
