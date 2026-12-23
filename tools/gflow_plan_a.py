"""Mac launchd scheduler for Stock Batch Manager Plan A. No generation outside the repo runner."""
import datetime as dt
import json, os, sys, subprocess, time
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Kuala_Lumpur")
KEY = "mac_daily_gflow"
# Also support existing launch agents that execute a copy in output/stock_manager.
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "tools" else HERE.parents[1]
BASE = ROOT/"output/stock_manager"
STATE = BASE/"gflow_plan_a_state.json"
sys.path.insert(0,str(ROOT))

def slot(now):
    hour = 17 if now.hour >= 17 or now.hour < 5 else 5
    return (now - dt.timedelta(days=int(now.hour < 5))).replace(hour=hour,minute=0,second=0,microsecond=0)

def platform(start):
    return "dreamstime" if (start.date()-dt.date(2026,12,22)).days%2==0 else "adobe"

def save(state):
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2))
    tmp.replace(STATE)

def settings(job,start):
    from stock_pipeline.gflow_image import GFLOW_NANO3_MODEL
    job.task_type="generate"
    job.name="GFlow 方案 A · 隔日轮换 · 每批 50 · 10–12 分钟 · 不上传"
    job.generation_method="gflow_only"
    job.image_model=GFLOW_NANO3_MODEL
    job.times=["05:00","17:00"]
    job.max_images=50
    job.platform=platform(start)
    job.upload_draft=False
    return job.validate()

def profile():
    raw=subprocess.check_output([ROOT/".venv/bin/gflow","auth","list","--json"],
        env=dict(os.environ,GFLOW_CLI_UPDATE_CHECK="0"),timeout=25,text=True)
    return next(x["name"] for x in json.loads(raw) if x.get("is_default") and x.get("cookies_present"))

def schedule_403_retry(state,profile):
    if profile.get("status")!="cooldown_403": return
    until=profile.get("cooldown_until_epoch") or profile.get("until")
    if not until or state.get("retries403",0)>=2: return
    state["due"]=float(until)+2
    state["retries403"]=state.get("retries403",0)+1

def tick(now):
    start=slot(now)
    state=json.loads(STATE.read_text()) if STATE.exists() else {}
    if state.get("slot")!=start.isoformat():
        if (now-start).total_seconds()>=300: return
        state=dict(slot=start.isoformat(),platform=platform(start),generated=0,used=0,model="nano3",due=0)
    # Leave the next launchd slot free, including generation/download time.
    if now-start >= dt.timedelta(hours=11,minutes=48): return
    if state.get("due") is None or now.timestamp()<state["due"] or state["used"]>=50: return
    from stock_pipeline import cron_runner as cr,cron_scheduler as cs
    from stock_pipeline.gflow_image import GFlowPacing,GFLOW_FALLBACK_PAUSE
    from stock_pipeline.manager_lanes import run_lanes
    job=cs.get_cron_job(ROOT,KEY)
    if not job or not job.enabled: return
    job=settings(job,start)
    cs.upsert_cron_job(ROOT,job)
    job.image_model=state["model"]
    job.max_images=50-state["used"]
    cloud={}
    def lanes(*args,**kw):
        emit=kw["emit"]
        def watch(event):
            if "gflow Plan A: nano3 2K quota reached (exit 47)" in str(event.get("message","")):
                state["model"]="gemini-nano-banana-2.1"
            emit(event)
        kw.update(emit=watch,gflow_only=True,prefer_gflow=True,skip_upload=True,max_workers=1,
            gflow_fallback=GFLOW_FALLBACK_PAUSE,gflow_profiles=(profile(),),
            gflow_pacing=GFlowPacing(pause_after_images=0,profile_switch_min_minutes=10,profile_switch_max_minutes=12))
        result=run_lanes(*args,**kw)
        cloud.update(result["lanes"].get("cloud",{}))
        return result
    # No resubmission if interrupted while a model call is in flight.
    state.update(due=None,status="IN_PROGRESS")
    save(state)
    report=cr.run_cron_job(ROOT,job,progress=print,lanes_runner=lanes)
    done=int(cloud.get("generated",0))
    state["generated"]+=done
    state["used"]+=max(done,int(cloud.get("generation_started",0)))
    status=report["status"]
    state.update(status=status,log=report.get("log_path"))
    if status=="PAUSED_COOLDOWN" and state["used"]<50:
        profiles=cloud.get("gflow_profile_status",[])
        if len(profiles)==1 and profiles[0]["status"]=="pacing" and cloud.get("resume_at"):
            state["due"]=dt.datetime.fromisoformat(cloud["resume_at"]).timestamp()+1
        elif len(profiles)==1:
            schedule_403_retry(state,profiles[0])
    elif status=="BUSY_SKIPPED":
        state["due"]=time.time()+60
    save(state)
    print("GFlow Plan A:",state)
    if status=="FAILED": raise SystemExit(1)

if __name__=="__main__": tick(dt.datetime.now(TZ))
