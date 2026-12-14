"""Somente leituras no laboratório oficial. A API pode registrar eventos de acesso."""
import json,sys
from pathlib import Path
from tools.http import QuantumAPI
from tools.delivery import get_delivery_status
from tools.contracts import ToolError
from datetime import datetime,UTC

api=QuantumAPI("https://tool-automation-fiap-production.up.railway.app","grupo-03")
report={"grupo":"grupo-03","horario_utc":datetime.now(UTC).isoformat(),"consultas":[]}
try:
    for sid in ("SHP-90045","SHP-90051","SHP-87421","SHP-00000"):
        r=get_delivery_status(api,{"shipment_id":sid})
        report["consultas"].append({"entrada":sid,"retorno":r})
        if r["ok"]:
            order=get_delivery_status(api,{"order_id":r["order_id"]})
            assert order==r
            assert get_delivery_status(api,{"order_id":r["order_id"],"shipment_id":sid})==r
        print(sid,r.get("status",r.get("error_code")),r.get("atraso_dias"))
    for endpoint in ("lab/error","lab/slow?seconds=10"):
        try:
            api.request("GET",endpoint)
            result={"ok":True}
        except ToolError as exc:
            result=exc.result()
        report["consultas"].append({"entrada":endpoint,"retorno":result})
        print(endpoint,result)
    events=api.request("GET","events?order_id=ORD-2026-10023&limit=5")
    items=events if isinstance(events,list) else events.get("items",events.get("events",[]))
    report["eventos"]={"consulta":"GET /events?order_id=ORD-2026-10023&limit=5","quantidade":len(items)}
    if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
finally:api.client.close()
