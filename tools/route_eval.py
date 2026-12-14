"""Route and coverage check: sample routes, low-cost rules, connections, and the share of random
airport pairs with offers. Run from anywhere: python3 tools/route_eval.py (takes about a minute)."""
import random, sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); import server as s
def nonstop(a,b): return [c for c in s.AIRLINE if s.flies(c,a,b)]
for a,b in [("STN","BCN"),("LGW","BCN"),("LHR","BCN"),("MAN","PRG"),("LHR","PRG"),("EDI","PRG"),("STN","CAT"),("LGW","PRG"),("MAN","BCN"),("EDI","BCN")]:
    print(a,b,nonstop(a,b))
print("LCC at LHR:", [c for c in s.AIRLINE if s.AIRLINE[c]["model"]=="low_cost" and s.serves(s.AIRLINE[c],"LHR")])
print("LCC at CAT:", [c for c in s.AIRLINE if s.AIRLINE[c]["model"]=="low_cost" and s.serves(s.AIRLINE[c],"CAT")])
p=s.paths("LGW","BCN",1); print("LGW-BCN via:", sorted({x[0][2] for x in p if len(x)==2}))
p=s.paths("MAN","JFK",1); print("MAN-JFK via:", sorted({x[0][2] for x in p if len(x)==2}))
r=random.Random(1); codes=[c for c,a in s.AIRPORTS.items() if a["size"]=="large"]; allc=list(s.AIRPORTS)
d=date(2027,5,14)
for name,pool in [("large",codes),("any",allc)]:
    ok=0
    for _ in range(150):
        a,b=r.sample(pool,2); ok+= bool(s.search(a,b,d,None,1,0,0,"economy",2))
    print(name, ok/150)
for o,dd in [("NAP","BRS"),("BRS","NAP"),("JFK","BCN"),("GLA","FAO"),("JFK","NAP"),("EDI","KRK"),("LHR","SYD"),("MAN","JFK")]:
    ps=s.paths(o,dd,2); print(o,dd,len(ps),sorted({"/".join(h[2] for h in p[:-1]) or "-" for p in ps}))
print([ (x[0], x[1]//60) for x in s.schedule("CR","JFK","FAO")] if s.flies("CR","JFK","FAO") else "no CR JFK-FAO")
