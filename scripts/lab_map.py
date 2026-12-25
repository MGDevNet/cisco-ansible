#!/usr/bin/env python3
"""Live home-lab map (READ-ONLY).

Logs into the Cisco devices with show commands only, builds the topology from
CDP + interface descriptions, adds OSPF/BGP adjacencies, pings the servers,
tracks running-config changes, and writes a self-refreshing HTML page.

Credentials: ~/.config/einstein/cisco-lab.env (CISCO_USER / CISCO_PASS).
Raw config snapshots (contain hashes) stay in ~/.local/share/einstein/labmap.
Usage: lab_map.py            (run once; cron runs it every 5 min)
"""
import datetime, difflib, hashlib, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from netmiko import ConnectHandler

HOME = os.path.expanduser("~")
ENV = f"{HOME}/.config/einstein/cisco-lab.env"
STATE = f"{HOME}/.local/share/einstein/labmap"
CONFIG = f"{HOME}/.config/einstein/lab-map.json"  # optional: your real addresses, kept out of git
_cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
OUTS = [os.path.expanduser(o) for o in _cfg.get("outputs", [f"{STATE}/index.html"])]

# Example addresses. Put your own in CONFIG as {"outputs": [...], "devices": {...}, "hosts": [...]}.
DEVICES = _cfg.get("devices", {  # mgmt ip -> role
    "10.0.50.1": "router",
    "10.0.50.2": "switch",
    "10.0.50.3": "switch",
})
# End hosts found by switch-port description -> (label, ip to ping, kind)
HOSTS = [tuple(h) for h in _cfg.get("hosts", [
    (r"server1", "server1", "10.0.11.2", "server"),
    (r"nas", "NAS", None, "storage"),
])]
SECRET_RX = re.compile(r"(secret|password|key|community|hash|crypto pki|certificate|^\s+[0-9A-F]{8}( [0-9A-F]{8})+)", re.I)
NOISE_RX = re.compile(r"^(! (Last configuration change|NVRAM config)|Current configuration|ntp clock-period)")


def g(d, *keys, default=""):
    for k in keys:
        if k in d and d[k] not in (None, "", []):
            v = d[k]
            return v[0] if isinstance(v, list) else v
    return default


def short(ifname):
    s = ifname.strip()
    for a, b in (("GigabitEthernet", "Gi"), ("TenGigabitEthernet", "Te"), ("FastEthernet", "Fa"),
                 ("Port-channel", "Po"), ("Loopback", "Lo"), ("Ethernet", "Eth")):
        s = s.replace(a, b)
    return s


def run(cmd_conn, cmd):
    try:
        r = cmd_conn.send_command(cmd, use_textfsm=True, read_timeout=40)
        return r if isinstance(r, list) else []
    except Exception:
        return []


def collect(ip, env):
    role = DEVICES[ip]
    d = {"ip": ip, "role": role, "ok": False}
    try:
        c = ConnectHandler(device_type="cisco_ios", host=ip, username=env["CISCO_USER"],
                           password=env["CISCO_PASS"], secret=env["CISCO_PASS"], conn_timeout=12)
        if not c.check_enable_mode():
            c.enable()
        d["hostname"] = c.find_prompt().strip("#>")
        ver = run(c, "show version")
        d["model"] = g(ver[0], "hardware", "platform") if ver else ""
        d["os"] = g(ver[0], "version", "running_image") if ver else ""
        d["uptime"] = g(ver[0], "uptime") if ver else ""
        d["cdp"] = run(c, "show cdp neighbors detail")
        d["ipint"] = run(c, "show ip interface brief")
        d["status"] = run(c, "show interfaces status") if role == "switch" else []
        d["trunks"] = parse_trunks(c.send_command("show interfaces trunk")) if role == "switch" else []
        d["ospf"] = run(c, "show ip ospf neighbor")
        d["bgp"] = run(c, "show ip bgp summary")
        d["config"] = c.send_command("show running-config", read_timeout=60)
        c.disconnect()
        d["ok"] = True
    except Exception as e:
        d["error"] = str(e).splitlines()[0][:120]
    return d


def parse_trunks(txt):
    """No TextFSM template for this on all IOS builds: take the 'Vlans allowed on trunk' block."""
    out, on = [], False
    for line in txt.splitlines():
        if line.startswith("Port"):
            on = "allowed on trunk" in line
            continue
        f = line.split()
        if on and len(f) == 2:
            out.append({"interface": f[0], "vlans_allowed_on_trunk": f[1]})
    return out


def ping(ip):
    return subprocess.run(["ping", "-c1", "-W1", ip], capture_output=True).returncode == 0


def track_changes(devs, ts):
    os.makedirs(f"{STATE}/configs", mode=0o700, exist_ok=True)
    log_p = f"{STATE}/changes.json"
    log = json.load(open(log_p)) if os.path.exists(log_p) else []
    for d in devs:
        if not d.get("ok"):
            continue
        name = d["hostname"]
        lines = [l for l in d.pop("config").splitlines() if not NOISE_RX.match(l)]
        p = f"{STATE}/configs/{name}.cfg"
        old = open(p).read().splitlines() if os.path.exists(p) else None
        if old is not None and old != lines:
            diff = [l for l in difflib.unified_diff(old, lines, lineterm="", n=0)
                    if l[:1] in "+-" and not l.startswith(("+++", "---"))]
            diff = [(l[0] + " <hidden secret line>") if SECRET_RX.search(l[1:]) else l for l in diff]
            log.insert(0, {"time": ts, "device": name, "diff": diff[:80]})
        if old != lines:
            with open(p, "w") as f:
                f.write("\n".join(lines))
            os.chmod(p, 0o600)
    log = log[:50]
    json.dump(log, open(log_p, "w"), indent=1)
    return log


def build(devs):
    nodes, links, seen = {}, [], set()
    ip_owner = {}
    for d in devs:
        name = d.get("hostname", d["ip"])
        d["name"] = name
        ifs = []
        for r in d.get("ipint", []):
            ipa = g(r, "ip_address", "ipaddr")
            if ipa and ipa != "unassigned":
                ip_owner[ipa] = name
            ifs.append({"if": short(g(r, "interface", "intf")), "ip": ipa,
                        "st": g(r, "status"), "pr": g(r, "proto", "protocol")})
        nodes[name] = {"id": name, "kind": d["role"], "mgmt": d["ip"], "ok": d.get("ok"),
                       "model": d.get("model", ""), "os": d.get("os", ""), "uptime": d.get("uptime", ""),
                       "ifs": ifs, "err": d.get("error", "")}
    names = {n.split(".")[0]: n for n in nodes}
    # physical links from CDP
    for d in devs:
        for r in d.get("cdp", []):
            nb = g(r, "neighbor_name", "destination_host").split(".")[0].split("(")[0]
            lp, rp = short(g(r, "local_interface", "local_port")), short(g(r, "neighbor_interface", "remote_port"))
            a, b = d["name"], names.get(nb, nb)
            if b not in nodes:
                nodes[b] = {"id": b, "kind": "router" if "Router" in g(r, "capabilities") else "other",
                            "mgmt": g(r, "mgmt_address", "management_ip"), "ok": None,
                            "model": g(r, "platform"), "ifs": []}
            key = tuple(sorted([(a, lp), (b, rp)]))
            if key in seen:
                continue
            seen.add(key)
            links.append({"a": a, "ap": lp, "b": b, "bp": rp, "type": "cdp", "up": True})
    # host links from switch port descriptions
    for d in devs:
        for r in d.get("status", []):
            desc, port = g(r, "name"), short(g(r, "port"))
            for rx, label, hip, kind in HOSTS:
                if desc and re.search(rx, desc, re.I):
                    if label not in nodes:
                        nodes[label] = {"id": label, "kind": kind, "mgmt": hip or "", "ok": ping(hip) if hip else None,
                                        "model": desc, "ifs": []}
                    links.append({"a": d["name"], "ap": port, "b": label, "bp": "",
                                  "type": "host", "up": g(r, "status") == "connected",
                                  "vlan": g(r, "vlan_id", "vlan")})
    # mark port-channel members
    for l in links:
        l["po"] = any(l is not m and l["type"] == "cdp" and {l["a"], l["b"]} == {m["a"], m["b"]} for m in links)
    # routing adjacencies
    for d in devs:
        for r in d.get("ospf", []):
            peer = ip_owner.get(g(r, "ip_address", "address"), g(r, "neighbor_id"))
            if peer == d["name"]:  # VRF-lite: neighbor lives on the same box -> show by router-id
                peer = f"{d['name']} RID {g(r, 'neighbor_id')}"
            links.append({"a": d["name"], "b": peer, "type": "ospf", "state": g(r, "state"),
                          "ap": short(g(r, "interface")), "bp": "", "up": "FULL" in g(r, "state").upper() or "2WAY" in g(r, "state").upper()})
            nodes.setdefault(peer, {"id": peer, "kind": "router", "mgmt": "", "ok": None, "model": "OSPF peer", "ifs": []})
        for r in d.get("bgp", []):
            nip = g(r, "bgp_neighbor", "bgp_neigh", "neighbor")
            st = g(r, "state_or_prefixes_received", "state_pfxrcd", "state")
            peer = ip_owner.get(nip, nip)
            if peer == d["name"]:
                peer = f"{d['name']} peer {nip}"
            links.append({"a": d["name"], "b": peer, "type": "bgp", "state": f"AS{g(r, 'neighbor_as', 'neigh_as')} {st}",
                          "ap": "", "bp": "", "up": str(st).isdigit()})
            nodes.setdefault(peer, {"id": peer, "kind": "router", "mgmt": nip, "ok": None, "model": "BGP peer", "ifs": []})
    # de-duplicate routing links (seen from both ends)
    out, rk = [], set()
    for l in links:
        if l["type"] in ("ospf", "bgp"):
            k = (l["type"], tuple(sorted([l["a"], l["b"]])))
            if k in rk:
                continue
            rk.add(k)
        out.append(l)
    trunks = {}
    for d in devs:
        for r in d.get("trunks", []):
            p = short(g(r, "interface", "port"))
            v = g(r, "vlans_allowed_on_trunk", "vlans_allowed_active_in_mgmt_domain", "vlans_forwarding")
            if v and p not in trunks.get(d["name"], {}):
                trunks.setdefault(d["name"], {})[p] = v
    return list(nodes.values()), out, trunks


HTML = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="60"><title>Home Lab Live Map</title>
<style>
:root{--bg:#f7f7f5;--fg:#1d1d1b;--mut:#6b6b66;--card:#fff;--line:#d8d6cf;--up:#2e7d4f;--down:#c0392b;--ospf:#2563eb;--bgp:#b45309;--unk:#8a8a85}
@media(prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--mut:#9b9a94;--card:#21211f;--line:#3a3935;--up:#4ade80;--down:#f87171;--ospf:#60a5fa;--bgp:#fbbf24;--unk:#77766f}}
body{margin:0;font:14px/1.45 system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}
header{padding:14px 20px;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap;border-bottom:1px solid var(--line)}
h1{font-size:18px;margin:0}.mut{color:var(--mut)}.wrap{display:grid;grid-template-columns:1fr 360px;gap:0}
@media(max-width:1000px){.wrap{grid-template-columns:1fr}}
svg{width:100%;height:auto;display:block}aside{border-left:1px solid var(--line);padding:12px 16px;max-height:calc(100vh - 60px);overflow:auto}
.legend span{margin-right:12px;white-space:nowrap}.sw{display:inline-block;width:18px;height:3px;vertical-align:middle;margin-right:4px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:10px 0}
.card h3{margin:0 0 4px;font-size:14px}table{border-collapse:collapse;width:100%;font-size:12px}td{padding:1px 4px;border-bottom:1px solid var(--line)}
pre{font:12px/1.35 ui-monospace,Consolas,monospace;white-space:pre-wrap;margin:4px 0}.add{color:var(--up)}.del{color:var(--down)}
.node rect{fill:var(--card);stroke:var(--line);stroke-width:1.5}.node text{fill:var(--fg);font-size:12px}.node .s{fill:var(--mut);font-size:10.5px}
.node{cursor:pointer}.lbl{fill:var(--mut);font-size:10px}.sel rect{stroke:var(--ospf);stroke-width:2.5}
</style></head><body>
<header><h1>Home Lab — live map</h1><span class="mut">updated <b id="ts"></b> · auto-refresh 60 s · data every 5 min (read-only)</span>
<span class="legend mut"><span><i class="sw" style="background:var(--up)"></i>link up</span><span><i class="sw" style="background:var(--down)"></i>down</span>
<span><i class="sw" style="background:var(--ospf);height:2px;border-top:2px dashed var(--ospf);background:none"></i>OSPF</span>
<span><i class="sw" style="border-top:2px dashed var(--bgp)"></i>BGP</span></span></header>
<div class="wrap"><div><svg id="map"></svg></div><aside><div id="info"><p class="mut">Click a device for interfaces &amp; IPs.</p></div>
<h3>Routing</h3><div id="rt"></div><h3>Recent config changes</h3><div id="chg"></div></aside></div>
<script>
const D=__DATA__;
document.getElementById('ts').textContent=D.ts;
const W=1000,tiers={router:0,other:0,switch:1,server:2,storage:2,ap:2},R={};
const by={};D.nodes.forEach(n=>{const t=tiers[n.kind]??2;(by[t]=by[t]||[]).push(n)});
Object.entries(by).forEach(([t,arr])=>{arr.sort((a,b)=>a.id.localeCompare(b.id));arr.forEach((n,i)=>{R[n.id]={x:(i+1)*W/(arr.length+1),y:80+t*190}})});
const H=Math.max(...Object.values(R).map(p=>p.y))+90,svg=document.getElementById('map');svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
const css=v=>getComputedStyle(document.documentElement).getPropertyValue(v);
let s='';const pair={};
D.links.forEach(l=>{const a=R[l.a],b=R[l.b];if(!a||!b)return;const k=[l.a,l.b].sort().join('|');const i=pair[k]=(pair[k]||0)+1;
 const off=(i-1)*14-(l.type=='cdp'&&l.po?7:0),dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy)||1,ox=-dy/len*off,oy=dx/len*off;
 const col=l.type=='ospf'?'var(--ospf)':l.type=='bgp'?'var(--bgp)':(l.up?'var(--up)':'var(--down)');
 const dash=l.type=='ospf'?'6 4':l.type=='bgp'?'2 4':'';
 const x1=a.x+ox,y1=a.y+oy,x2=b.x+ox,y2=b.y+oy;
 s+=`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${col}" stroke-width="${l.type=='cdp'?2.5:2}" stroke-dasharray="${dash}"><title>${l.a} ${l.ap||''} ↔ ${l.b} ${l.bp||''} ${l.state||''} ${l.vlan?'vlan '+l.vlan:''}</title></line>`;
 const t=.2;if(l.ap)s+=`<text class="lbl" x="${x1+(x2-x1)*t+4}" y="${y1+(y2-y1)*t}">${l.ap}</text>`;
 if(l.bp)s+=`<text class="lbl" x="${x1+(x2-x1)*(1-t)+4}" y="${y1+(y2-y1)*(1-t)}">${l.bp}</text>`;
 if(l.type!='cdp'&&l.type!='host')s+=`<text class="lbl" x="${(x1+x2)/2+6}" y="${(y1+y2)/2-4}" style="fill:${col}">${l.type.toUpperCase()} ${l.state||''}</text>`;});
D.nodes.forEach(n=>{const p=R[n.id],w=170,h=46;const dot=n.ok===true?'var(--up)':n.ok===false?'var(--down)':'var(--unk)';
 s+=`<g class="node" data-id="${n.id}" transform="translate(${p.x-w/2},${p.y-h/2})"><rect width="${w}" height="${h}" rx="8"/>
 <circle cx="12" cy="14" r="5" fill="${dot}"/><text x="22" y="18" font-weight="600">${n.id}</text>
 <text class="s" x="10" y="35">${(n.mgmt||'')+' '+(n.model||'').slice(0,16)}</text></g>`;});
svg.innerHTML=s;
const esc=t=>String(t).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
svg.querySelectorAll('.node').forEach(g=>g.onclick=()=>{svg.querySelectorAll('.sel').forEach(x=>x.classList.remove('sel'));g.classList.add('sel');
 const n=D.nodes.find(x=>x.id==g.dataset.id),tr=D.trunks[n.id]||{};
 let h=`<div class="card"><h3>${esc(n.id)}</h3><div class="mut">${esc(n.model||'')} ${esc(n.os||'')}<br>${n.uptime?'up '+esc(n.uptime):''} ${n.err?'<b class=del>'+esc(n.err)+'</b>':''}</div>`;
 if(n.ifs.length)h+='<table>'+n.ifs.map(i=>`<tr><td>${esc(i.if)}</td><td>${esc(i.ip)}</td><td class="${i.pr=='up'?'add':'mut'}">${esc(i.st)}/${esc(i.pr)}</td></tr>`).join('')+'</table>';
 if(Object.keys(tr).length)h+='<div class="mut" style="margin-top:6px">Trunks</div><table>'+Object.entries(tr).map(([p,v])=>`<tr><td>${p}</td><td>${esc(v)}</td></tr>`).join('')+'</table>';
 document.getElementById('info').innerHTML=h+'</div>';});
const rl=D.links.filter(l=>l.type=='ospf'||l.type=='bgp');
document.getElementById('rt').innerHTML=rl.length?'<table>'+rl.map(l=>`<tr><td>${l.type.toUpperCase()}</td><td>${esc(l.a)} ↔ ${esc(l.b)}</td><td class="${l.up?'add':'del'}">${esc(l.state)}</td></tr>`).join('')+'</table>':'<p class="mut">No OSPF or BGP neighbors yet — they appear here (and as dashed lines) as soon as you bring them up.</p>';
document.getElementById('chg').innerHTML=D.changes.length?D.changes.slice(0,15).map(c=>`<div class="card"><b>${esc(c.device)}</b> <span class="mut">${esc(c.time)}</span><pre>${c.diff.map(l=>`<span class="${l[0]=='+'?'add':'del'}">${esc(l)}</span>`).join('\n')}</pre></div>`).join(''):'<p class="mut">No changes since tracking started.</p>';
</script></body></html>"""


def main():
    env = dict(l.strip().split("=", 1) for l in open(ENV) if "=" in l)
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with ThreadPoolExecutor(4) as ex:
        devs = list(ex.map(lambda ip: collect(ip, env), DEVICES))
    changes = track_changes(devs, ts)
    nodes, links, trunks = build(devs)
    data = json.dumps({"ts": ts, "nodes": nodes, "links": links, "trunks": trunks, "changes": changes})
    page = HTML.replace("__DATA__", data.replace("</", "<\\/"))
    for p in OUTS:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(page)
        except OSError:
            pass
    print(ts, " ".join(f"{d.get('hostname', d['ip'])}:{'ok' if d['ok'] else 'FAIL'}" for d in devs),
          f"links={len(links)} changes={len(changes)}")


if __name__ == "__main__":
    main()
