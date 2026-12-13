"""Offline CLI replies for native proxy and account switch probes."""
import json
import time


def stream(agent, path, model, answer):
    if path.endswith("/chat/completions"):
        chunks = [
            dict(id="chatcmpl-1", object="chat.completion.chunk", created=int(time.time()), model=model,
                 choices=[dict(index=0, delta=delta, finish_reason=finish)])
            for delta, finish in [({"role": "assistant"}, None), ({"content": answer}, None), ({}, "stop")]
        ]
        return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()
    events = reply_events(agent, model, answer)
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def reply_events(agent, model, answer):
    if agent == "claude":
        message = dict(id="msg", type="message", role="assistant", model=model, content=[], stop_reason=None,
                       stop_sequence=None, usage=dict(input_tokens=11, output_tokens=2))
        return [
            dict(type="message_start", message=message),
            dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
            dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=answer)),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="end_turn"), usage=dict(output_tokens=2)),
            dict(type="message_stop"),
        ]
    item = dict(id="msg", type="message", role="assistant", status="completed",
                content=[dict(type="output_text", text=answer, annotations=[])])
    response = dict(id="resp", object="response", status="completed", model=model, output=[item],
                    created_at=int(time.time()), usage=dict(input_tokens=11, output_tokens=2, total_tokens=13))
    return [dict(type="response.created", response={**response, "status": "in_progress", "output": []}),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=response)]
