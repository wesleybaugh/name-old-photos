"""A stand-in for Ollama used by the tests: it pulls names, a year and a place out of the words, the way a helpful model would."""
import asyncio, json, os, re, sys
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
app = FastAPI()
NAMES = (("ruth", "Ruth Hale"), ("joe", "Joe Hale"), ("ann", "Ann Hale"), ("mike", "Mike Hale"), ("sam", "Sam Hale"), ("me", "Ruth Hale"))

@app.get("/api/tags")
async def tags(): return {"models": [{"name": "qwen3:8b"}]}

@app.post("/api/chat")
async def chat(request: Request):
    body = await request.json(); user = body["messages"][-1]["content"]; said = user.split("They said: ")[-1]
    await asyncio.sleep(float(os.environ.get("THINK", "0.15")))
    if "FAIL" in said: return JSONResponse({"error": "boom"}, status_code=500)
    low = said.lower(); names = []
    for k, v in NAMES:
        if re.search(r"\b%s\b" % k, low) and v not in names: names.append(v)
    prev = {}
    m = re.search(r"The label so far: (\{.*\})", user)
    if m: prev = json.loads(m.group(1))
    y = re.search(r"(19|20)\d\d(s)?", said)
    out = {"people": (prev.get("people") or []) + [n for n in names if n not in (prev.get("people") or [])], "year": y.group(0) if y else prev.get("year", ""),
           "place": "the lake cabin" if "cabin" in low else prev.get("place", ""),
           "note": "Christmas morning, just after the presents were opened." if "christmas" in low else prev.get("note", ""),
           "cant_tell": "don't know" in low, "ask": "Which Joe do you mean?" if "which" in low else ""}
    return {"message": {"content": json.dumps(out)}}

if __name__ == "__main__":
    import uvicorn; uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1] if len(sys.argv) > 1 else 11999), log_level="warning")
