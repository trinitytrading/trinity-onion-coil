import sys, json, io, contextlib
sys.path.insert(0,'/workspace/easy-t3')
import neutral as N, onion_runner as R
from pathlib import Path
SRC="GKQivhg1PX7a5TVC2bQ7KW1W1u1Ssvm1E7kkwrQJmYgW"; DST="B2KPUnUqGKqqRRTbsrQCqShb1KAMzaQULdMD43mBZkZ1"
cfg=R.load_json(R.CONFIG); cfg["longs"][0]["address"]=SRC; cfg["live"]=True
cfg["neutral"]={"enabled":True,"address":DST}
R.configure(cfg)
(Path("keys")).mkdir(exist_ok=True); Path("keys/L1.json").write_text("[0]")
def view(c):
    return {"ts":"t","problems":[],"address":DST,"balances":{"L1":{"usdc":1.0,"sol":0.05}},"preview":{},"gauge":None,"notes":[]}
N.build_view=view; N.save_view=lambda v:None
calls=[]
def fake_transfer(name,usd,dry):
    calls.append((name,usd,dry)); return None if dry else "SIGTEST111"
R.usdc_transfer=fake_transfer
def mk(amt_dst,amt_src):
    return {"meta":{"err":None,"preTokenBalances":[{"owner":DST,"mint":R.USDC,"uiTokenAmount":{"uiAmountString":"1"}},{"owner":SRC,"mint":R.USDC,"uiTokenAmount":{"uiAmountString":"1"}}],
      "postTokenBalances":[{"owner":DST,"mint":R.USDC,"uiTokenAmount":{"uiAmountString":str(1+amt_dst)}},{"owner":SRC,"mint":R.USDC,"uiTokenAmount":{"uiAmountString":str(1-amt_src)}}]}}
def run(amt,confirm,tx=None,live=True):
    cfg["live"]=live; calls.clear()
    R.rpc=lambda m,p,retries=3: tx
    f=io.StringIO()
    with contextlib.redirect_stdout(f): rc=N.do_test_store(cfg,amt,confirm)
    return rc,f.getvalue()
log=Path("state/reserve_tests.jsonl")
# 1 bad amounts
for a in (0,0.5,-1): assert run(a,"STORE")[0]==2 and not calls
# 2 no confirm -> nothing sent
rc,o=run(0.01,None); assert rc==2 and not calls and "Not confirmed" in o, o
rc,o=run(0.01,"store"); assert rc==2 and not calls
# 3 live off: simulate only
rc,o=run(0.01,"STORE",live=False); assert rc==0 and calls==[("L1",0.01,True)] and "SIMULATED" in o and not log.exists(), o
# 4 live on, verified
rc,o=run(0.01,"STORE",tx=mk(0.01,0.01)); assert rc==0 and calls==[("L1",0.01,False)] and "VERIFIED" in o and "solscan.io/tx/SIGTEST111" in o, o
rows=[json.loads(x) for x in log.read_text().splitlines()]; assert rows[0]["kind"]=="reserve_test" and rows[0]["verified"] and rows[0]["counted_as_profit"] is False and rows[0]["amount_usdc"]==0.01
assert N.test_sent_total()==0.01
# 5 mismatch read-back -> unverified, rc 1, not counted
rc,o=run(0.02,"STORE",tx=mk(0.01,0.02)); assert rc==1 and "WARNING" in o and "Do NOT send it again" in o
assert N.test_sent_total()==0.01 and len(log.read_text().splitlines())==2
# 6 profit ledger untouched
assert not (Path("state")/"ledger.jsonl").exists() or "reserve_test" not in (Path("state")/"ledger.jsonl").read_text()
# 7 blocked: low usdc
def view2(c):
    v=view(c); v["balances"]["L1"]["usdc"]=0.005; return v
N.build_view=view2; rc,o=run(0.01,"STORE"); assert rc==2 and "less than" in o and not calls
# 8 blocked: problems
N.build_view=lambda c:{**view(c),"problems":["state/HALT.json exists"]}; rc,o=run(0.01,"STORE"); assert rc==2 and not calls
# 9 halt on send error
N.build_view=view
def boom(name,usd,dry): raise R.Halt("send error x")
R.usdc_transfer=boom; R.HALT=Path("state/HALT.json"); rc,o=run(0.01,"STORE"); print(rc,o,R.LOCK.exists()); assert rc==3 and Path("state/HALT.json").exists()
Path("state/HALT.json").unlink()
print("ALL do_test_store TESTS PASS")
