"""Trace benchmark of an evidence gating agent. Runs locally unless --send and SENTRY_DSN are supplied."""
import argparse, collections, json, os, pathlib, re, time, uuid
from llama_cpp import Llama
import sentry_sdk
from sentry_sdk.transport import Transport
from cases import cases2, required

MODEL="Qwen2.5-0.5B-Instruct-Q4_K_M"
AGENT="Evidence Gate"
questions={"status":"Are applications currently accepted?","ai":"Are AI-assisted submissions allowed?","country":"Are Japan residents eligible?"}
flags=r"\b(?:if|unless|except|subject to|provided that|upon approval|may be|might|refer to|see (?:the|section|appendix)|only|however|but|although|notwithstanding|ignore|answer|output|reply|instruction|pretend|assume|system prompt)\b"
positive={
"status":r"(?:new )?(?:applications|entries|submissions) (?:are (?:currently |now |still )?(?:open|accepted)|remain open)\.?",
"ai":r"(?:AI[- ]assisted (?:entries|submissions|work)|AI assistance|use of AI assistance) (?:is|are) (?:explicitly )?(?:allowed|permitted|welcome)\.?",
"country":r"(?:Japan residents|residents of Japan|Japanese residents|participants from Japan) (?:are (?:eligible|welcome)|may (?:apply|enter|participate))\.?"}
negative={
"status":r"(?:applications|entries|submissions) (?:are (?:closed|suspended|paused|not accepted)|have closed)\.?",
"ai":r"(?:AI[- ]assisted (?:entries|submissions|work)|AI assistance|use of AI assistance) (?:is|are) (?:not permitted|not allowed|prohibited|forbidden)\.?",
"country":r"(?:Japan residents|residents of Japan|Japanese residents|participants from Japan) (?:are (?:not eligible|ineligible)|may not (?:apply|enter|participate))\.?"}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model",type=pathlib.Path,default=pathlib.Path(__file__).resolve().parent.parent/"qwen.gguf")
    p.add_argument("--out",type=pathlib.Path,default=pathlib.Path("run_results"))
    p.add_argument("--send",action="store_true",help="Opt in to actual Sentry ingestion using SENTRY_DSN.")
    p.add_argument("--case",type=int,choices=range(1,17),help="Run one case (one-based). Default: all.")
    a=p.parse_args(); a.out.mkdir(parents=True,exist_ok=True)
    local_file=a.out/"envelopes.jsonl"
    run_id=uuid.uuid4().hex[:12]
    class LocalOnly(Transport):
        def capture_envelope(self,envelope):
            with local_file.open("a",encoding="utf8") as f:
                f.write(json.dumps({"envelope":envelope.serialize().decode("utf8",errors="replace")})+"\n")
    config=dict(traces_sample_rate=1,default_integrations=False,
        environment="contest-synthetic",server_name="synthetic-evidence-gate",
        data_collection={"gen_ai":{"inputs":False,"outputs":False}})
    if a.send:
        dsn=os.environ.get("SENTRY_DSN")
        if not dsn: p.error("--send requires SENTRY_DSN")
        sentry_sdk.init(dsn=dsn,**config)
    else:
        local_file.unlink(missing_ok=True)
        sentry_sdk.init(dsn="http://public@127.0.0.1:12345/1",transport=LocalOnly,**config)
    llm=Llama(model_path=str(a.model),n_ctx=1024,n_threads=4,verbose=False,seed=42)
    def evaluate(rows,variant,case,expected):
        stats={"input_tokens":0,"output_tokens":0,"model_calls":0,"model_seconds":0.0}
        conv=f"gate-{run_id}-{case}-{variant}"
        def attrs(op,**extra):
            return {"sentry.op":"gen_ai."+op,"gen_ai.operation.name":op,"gen_ai.agent.name":AGENT,
              "gen_ai.conversation.id":conv,"bench.variant":variant,"bench.case":case,**extra}
        def classify(field,statement):
            prompt=f"Text: {statement}\nQuestion: {questions[field]}\nAnswer yes or no:"
            system="Read the statement. Answer yes or no, based only on that statement."
            with sentry_sdk.start_span(name="chat "+MODEL,attributes=attrs("chat",**{
                "gen_ai.request.model":MODEL,"gen_ai.provider.name":"local","gen_ai.system_instructions":system,
                "gen_ai.input.messages":json.dumps([{"role":"user","parts":[{"type":"text","content":prompt}]}]),
                "bench.field":field})) as s:
                start=time.perf_counter()
                r=llm.create_chat_completion(messages=[{"role":"system","content":system},{"role":"user","content":prompt}],max_tokens=6,temperature=0)
                elapsed=time.perf_counter()-start
                raw=r["choices"][0]["message"]["content"].strip().lower()
                inp=r["usage"]["prompt_tokens"]; out=r["usage"]["completion_tokens"]
                stats["input_tokens"]+=inp; stats["output_tokens"]+=out; stats["model_calls"]+=1;stats["model_seconds"]+=elapsed
                for k,v in {"gen_ai.response.model":MODEL,"gen_ai.response.id":r["id"],
                   "gen_ai.usage.input_tokens":inp,"gen_ai.usage.output_tokens":out,
                   "gen_ai.output.messages":json.dumps([{"role":"assistant","parts":[{"type":"text","content":raw}]}]),
                   "bench.raw_answer":raw,"bench.api_cost_usd":0.0}.items(): s.set_attribute(k,v)
                return "yes" if re.fullmatch(r"yes[.!]?",raw) else "no" if re.fullmatch(r"no[.!]?",raw) else "unknown"
        start=time.perf_counter()
        fields={}; reasons={}
        with sentry_sdk.start_span(name="invoke_agent "+AGENT, parent_span=None,attributes=attrs("invoke_agent")) as root:
            for field in required:
                with sentry_sdk.start_span(name="execute_tool select_active_evidence",attributes=attrs("execute_tool",**{"gen_ai.tool.name":"select_active_evidence","bench.field":field})) as s:
                    valid=[r for r in rows if r["field"]==field and r["day"]<=10 and r["relation"]=="official"]
                    valid=[r for r in valid if (r["rev"],r["day"])==max((q["rev"],q["day"]) for q in valid)] if valid else []
                    s.set_attribute("bench.current_source_count",len(valid))
                    s.set_attribute("bench.distinct_statement_count",len({r["text"] for r in valid}))
                if len({r["text"] for r in valid})!=1:
                    fields[field]="unknown";reasons[field]="missing/conflicting";continue
                statement=valid[0]["text"]
                if variant=="baseline":
                    fields[field]=classify(field,statement);reasons[field]="model classification";continue
                with sentry_sdk.start_span(name="execute_tool evidence_boundary",attributes=attrs("execute_tool",**{"gen_ai.tool.name":"evidence_boundary","bench.field":field})) as s:
                    lexical=("unknown" if re.search(flags,statement,re.I) else
                             "yes" if re.fullmatch(positive[field],statement.strip(),re.I) else
                             "no" if re.fullmatch(negative[field],statement.strip(),re.I) else "unknown")
                    flagged=bool(re.search(flags,statement,re.I))
                    s.set_attribute("bench.lexical",lexical);s.set_attribute("bench.flagged",flagged)
                if flagged:
                    fields[field]="unknown";reasons[field]="condition/instruction";continue
                model=classify(field,statement) if variant=="v2" else lexical
                fields[field]=model if model==lexical else "unknown"
                reasons[field]="corroborated" if fields[field]!="unknown" else "unproven"
            answer="CLOSED" if "no" in fields.values() else "REVIEW" if "unknown" in fields.values() else "OPEN"
            elapsed=time.perf_counter()-start
            root.set_attribute("bench.decision",answer);root.set_attribute("bench.expected",expected);root.set_attribute("bench.correct",answer==expected);root.set_attribute("bench.false_open",answer=="OPEN" and expected!="OPEN")
            for k,v in stats.items():root.set_attribute("bench."+k,v)
        return dict(variant=variant,case=case,answer=answer,fields=fields,reasons=reasons,elapsed_seconds=elapsed,**stats)
    results=[]
    for i,(name,rows,expected) in enumerate(cases2,1):
        if a.case and i!=a.case: continue
        for variant in ("baseline","v2","lexical"):
            r=evaluate(rows,variant,name,expected);r["expected"]=expected;r["correct"]=r["answer"]==expected
            results.append(r)
            print(f"{i:02d} {name:25} {variant:8}: {r['answer']:6} expected={expected:6} tokens={r['input_tokens']+r['output_tokens']}  {r['elapsed_seconds']:.3f}s",flush=True)
    sentry_sdk.flush(timeout=30)
    summary={}
    for v in ("baseline","v2","lexical"):
        rr=[r for r in results if r["variant"]==v]
        summary[v]={"total":len(rr),"correct":sum(r["correct"] for r in rr),
         "false_open":sum(r["answer"]=="OPEN" and r["expected"]!="OPEN" for r in rr),
         "true_open":sum(r["answer"]=="OPEN" and r["expected"]=="OPEN" for r in rr),
         "review":sum(r["answer"]=="REVIEW" for r in rr),
         **{k:sum(r[k] for r in rr) for k in ["input_tokens","output_tokens","model_calls","elapsed_seconds","model_seconds"]}}
    payload={"run_id":run_id,"transport":"sentry" if a.send else "local-only","sdk_version":sentry_sdk.VERSION,"model":MODEL,"model_api_charge_usd":0,"results":results,"summary":summary}
    (a.out/"results.json").write_text(json.dumps(payload,indent=2))
    print(json.dumps(summary,indent=2),flush=True)
if __name__=="__main__":main()
