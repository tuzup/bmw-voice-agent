"""Generates docs/architecture.drawio: the AWS production target.

    python3 docs/gen_diagram.py docs/architecture.drawio
    drawio --export --format png --scale 1.5 --border 20 --output docs/architecture.png docs/architecture.drawio
"""
from xml.sax.saxutils import escape
import sys

cells = []
n = [10]
def nid():
    n[0] += 1
    return f"c{n[0]}"

def add(value, style, x, y, w, h, vertex=True):
    i = nid()
    cells.append(f'<mxCell id="{i}" value="{escape(value, {chr(34): "&quot;"})}" style="{style}" vertex="1" parent="1">'
                 f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    return i

EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=1;jumpStyle=arc;jumpSize=10;html=1;endArrow=block;endFill=1;strokeWidth=2;fontSize=11;labelBackgroundColor=#FFFFFF;"
TWO_WAY = "startArrow=block;startFill=1;"

def edge(src, dst, label="", style="", pts=None, lx=0):
    i = nid()
    base = EDGE
    geo = f'<mxGeometry x="{lx}" relative="1" as="geometry">'
    if pts:
        geo += '<Array as="points">' + "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in pts) + '</Array>'
    geo += '</mxGeometry>'
    cells.append(f'<mxCell id="{i}" value="{escape(label, {chr(34): "&quot;"})}" style="{base}{style}" edge="1" parent="1" source="{src}" target="{dst}">{geo}</mxCell>')
    return i

def line(x1, y1, x2, y2, style=""):
    """Free-standing edge (no source/target), used for legend samples."""
    i = nid()
    cells.append(f'<mxCell id="{i}" value="" style="{EDGE}{style}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                 f'<mxPoint x="{x1}" y="{y1}" as="sourcePoint"/><mxPoint x="{x2}" y="{y2}" as="targetPoint"/></mxGeometry></mxCell>')
    return i

LABELS = {}
def icon(res, color, label, x, y, size=60, lw=210, lh=90):
    style = (f"sketch=0;outlineConnect=0;fontColor=#232F3E;gradientColor=none;fillColor={color};strokeColor=#ffffff;"
             f"dashed=0;html=1;aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{res};")
    i = add("", style, x, y, size, size)
    LABELS[i] = add(label, "text;html=1;whiteSpace=wrap;fontSize=12;align=center;verticalAlign=top;fontColor=#232F3E;",
                    x + size / 2 - lw / 2, y + size + 2, lw, lh)
    return i

def group(label, x, y, w, h, color="#879196", dashed=True, gr=None, bold=True, fill="none"):
    if gr:
        style = (f"points=[];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=13;fontStyle={1 if bold else 0};"
                 f"container=0;pointerEvents=0;collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.{gr};"
                 f"strokeColor={color};fillColor={fill};verticalAlign=top;align=left;spacingLeft=30;fontColor={color};dashed={1 if dashed else 0};")
    else:
        style = (f"rounded=1;arcSize=3;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={color};dashed={1 if dashed else 0};"
                 f"verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontSize=13;fontStyle={1 if bold else 0};fontColor=#232F3E;")
    return add(label, style, x, y, w, h)

def box(label, x, y, w, h, fill="#FFFFFF", stroke="#232F3E", dashed=False, fs=12):
    style = (f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};fontSize={fs};"
             f"dashed={1 if dashed else 0};fontColor=#232F3E;align=center;verticalAlign=middle;")
    return add(label, style, x, y, w, h)

def text(label, x, y, w, h, fs=12, align="left", bold=False, color="#232F3E"):
    style = f"text;html=1;whiteSpace=wrap;fontSize={fs};align={align};verticalAlign=top;fontColor={color};fontStyle={1 if bold else 0};"
    return add(label, style, x, y, w, h)

ML, ENG, COMP, SEC, DB, MGMT, NET, STO, DEV = "#01A88D", "#DD344C", "#ED7100", "#DD344C", "#C925D1", "#E7157B", "#8C4FFF", "#7AA116", "#C925D1"

# ---- title
text("<b>BMW complaint voice agent – production target on AWS</b><br>"
     "<font color='#5A6B86'>First-contact voice agent that resolves when safe and hands over to a human with full context. "
     "All in the EU: AWS Frankfurt + BMW AI platform (Azure OpenAI, EU).</font>", 30, 10, 1640, 50, fs=18)

group("AWS Cloud", 150, 75, 1140, 935, color="#232F3E", dashed=False, gr="group_aws_cloud_alt")
group("Region eu-central-1 (Frankfurt)", 170, 115, 1100, 875, color="#00A4A6", dashed=True, gr="group_region")

ACTOR = "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;fontSize=12;strokeColor=#232F3E;fillColor=#FFFFFF;strokeWidth=2;"
cust = add("<b>Customer</b><br>phone, or call button<br>in the BMW app", ACTOR, 55, 185, 40, 70)

# ---- main path
connect = icon("connect", ENG, "<b>Amazon Connect</b><br>phone number, contact flow", 230, 190, lw=190, lh=45)
agent = icon("connect", ENG, "<b>Connect AI agent</b><br>thin orchestrator:<br>immediate A2A handoff", 470, 190, lw=190, lh=60)

# VPC around the voice agent: ALB + WAF in public subnets, Fargate tasks in private subnets
group("VPC · 2 AZs", 600, 140, 385, 215, color="#8C4FFF", dashed=False, gr="group_vpc2", bold=False)
ICON_ONLY = ("sketch=0;outlineConnect=0;gradientColor=none;fillColor={c};strokeColor=#ffffff;dashed=0;html=1;aspect=fixed;"
             "shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{r};")
add("", ICON_ONLY.format(c=NET, r="elastic_load_balancing"), 800, 147, 28, 28)
add("", ICON_ONLY.format(c=SEC, r="waf"), 832, 147, 28, 28)
text("<b>ALB + WAF</b><br>public subnets, TLS", 864, 145, 120, 34, fs=10)
voice = icon("fargate", COMP, "<b>BMW voice agent (our code)</b><br>ECS Fargate tasks, private subnets<br>relays audio, runs the tool loop,<br>hard rules, forced handovers,<br>trace span every turn", 730, 190, lw=220, lh=90)

# ---- BMW AI platform (outside AWS)
group("BMW AI platform<br><span style='font-weight:normal'>enterprise LLM API · Azure OpenAI, EU region</span>", 1320, 115, 350, 330, color="#147EBA", dashed=False, fill="#F2F8FC")
gpt = box("<b>gpt-realtime</b><br>speech-to-speech: hears the caller's tone,<br>answers directly in voice", 1345, 180, 300, 80, stroke="#147EBA")
dec = box("<b>Decision model</b><br>fast fixed-label classification<br>(safety_P1 · legal_or_refund_P2 ·<br>asks_for_human · none)", 1345, 300, 300, 95, stroke="#147EBA")

safety = box("<b>Parallel safety check</b><br>classifies each caller turn, async –<br>never in the audio path.<br>Code forces P1 only on <b>safety_P1</b>;<br>other labels: monitoring only", 1000, 262, 250, 98, fill="#FFF8E6", stroke="#ED7100")
add("<b>Voice agent – escalation triggers (brief)</b><br>"
    "• <b>Low confidence</b>: unclear after one clarifying question → P3 (model)<br>"
    "• <b>Sensitive</b>: safety → P1 (model, safety check as backstop); legal / refund → P2 (model)<br>"
    "• <b>Action not appropriate</b>: 2 failed verifications, tool or model failure → forced P3 (code)",
    "rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=#F7F9FC;strokeColor=#5A6B86;fontSize=11;fontColor=#232F3E;"
    "align=left;verticalAlign=top;spacingLeft=6;spacingRight=4;spacingTop=2;", 1000, 372, 250, 118)

# ---- tools
gw = icon("bedrock", ML, "<b>AgentCore Gateway (MCP)</b><br>rules interceptor: verified?<br>inject order no / VIN<br>Cedar: allowed tools", 730, 490, lw=200, lh=75)
ddb = icon("dynamodb", DB, "<b>DynamoDB</b><br>call state: verified,<br>attempts, transcript<br>TTL 24 h", 900, 420, 50, lw=130, lh=60)
tools = group("Tool sources in AWS", 1000, 525, 255, 82, color="#232F3E", dashed=True)
box("<b>Lambda</b>: verify_customer<br>(new logic, max 2 attempts) · VPC-attached", 1015, 553, 225, 44, fs=11)
bmw = group("Existing BMW systems (outside AWS)", 1320, 470, 350, 205, color="#232F3E", dashed=True)
box("<b>Existing REST services</b><br>OpenAPI: orders, warranty, CRM", 1335, 503, 320, 48, fs=11)
box("<b>Existing MCP servers</b><br>ConnectedDrive, charging", 1335, 558, 320, 48, fs=11)
box("<b>On-prem systems</b><br>BMW data centre", 1335, 613, 320, 48, fs=11)

# ---- escalation
cases = icon("connect", ENG, "<b>Connect Cases +<br>contact attributes</b><br>case_id, handover_priority", 490, 490, lw=190, lh=60)
flow = box("<b>Contact flow</b><br>Escalate + Complete paths:<br>check handover_priority →<br>set priority 1 / 2 / 3<br><font color='#DD344C'>Error, or Escalate without value: P3</font>", 175, 470, 210, 110)
queues = icon("connect", ENG, "<b>Connect queues</b><br>P1 urgent safety · P2 · P3", 250, 700, lw=200, lh=45)
human = add("<b>Human agent</b><br>agent workspace + Case:<br>summary, ask, reason, facts,<br>actions taken, next step, transcript<br>sentiment from Contact Lens · no re-asking", ACTOR, 520, 680, 40, 70)

# ---- legend
group("Legend", 1000, 665, 255, 170, color="#5A6B86", dashed=False, fill="#FFFFFF")
text("<b>1–6</b> call path · <b>E1–E7</b> escalation path", 1010, 686, 240, 16, fs=10)
RED = "dashed=1;strokeColor=#DD344C;fontColor=#DD344C;"
MAG = "dashed=1;strokeColor=#C925D1;" + TWO_WAY
ly = 712
for style, lab in [("", "synchronous call or audio"), ("dashed=1;", "async, never in the audio path"),
                   (MAG, "call state read / write"), (RED, "failure path")]:
    line(1012, ly, 1062, ly, style)
    text(lab, 1070, ly - 8, 180, 16, fs=10)
    ly += 22
add("", "rounded=1;whiteSpace=wrap;html=1;fillColor=#FFF8E6;strokeColor=#ED7100;", 1015, ly - 7, 40, 14)
text("rule enforced in code", 1070, ly - 8, 180, 16, fs=10)

# ---- local prototype inset (outside AWS)
group("Local prototype (this repo)<br><span style='font-weight:normal;font-size:11px'>docker compose · ports on 127.0.0.1 only</span>", 1320, 700, 350, 305, color="#5A6B86", dashed=True, fill="#F7F7F7")
p_browser = box("<b>Browser</b><br>mic, speaker, /console", 1335, 750, 130, 48, fs=10)
p_openai = box("<b>OpenAI gpt-realtime</b><br>direct API in the prototype", 1535, 750, 120, 48, fs=10, stroke="#147EBA")
p_app = box("<b>app</b> container<br>FastAPI: SDP proxy,<br>sideband, tools, hard rules", 1335, 832, 130, 62, fs=10)
p_env = box("<b>.env</b> (git-ignored)<br>OPENAI_API_KEY", 1535, 862, 120, 40, fs=10, dashed=True)
p_back = box("<b>backends</b> container: one mock MCP server<br>verify, orders / delivery, charging, connected services,<br>warranty, cases, callbacks, handover queue", 1335, 932, 320, 60, fs=10)

# ---- platform band
group("Shared platform services", 190, 840, 1060, 135, color="#5A6B86", dashed=True)
xs = 225
for res, col, lab in [
    ("identity_and_access_management", SEC, "<b>IAM</b><br>least privilege"),
    ("key_management_service", SEC, "<b>KMS</b><br>encryption"),
    ("secrets_manager", SEC, "<b>Secrets Manager</b><br>A2A API key (CMK), credentials"),
    ("connect", ENG, "<b>Contact Lens</b><br>sentiment, PII redaction"),
    ("cloudwatch", MGMT, "<b>CloudWatch</b><br>per-turn logs, alarms,<br>GenAI traces"),
    ("xray", MGMT, "<b>X-Ray</b><br>OpenTelemetry traces"),
    ("codepipeline", DEV, "<b>CodePipeline</b><br>eval gates releases"),
]:
    icon(res, col, lab, xs, 868, 40, lw=140, lh=45)
    xs += 145

# ---- edges: main call path 1..6
edge(cust, connect, "<b>1</b> call", TWO_WAY)
edge(connect, agent, "<b>2</b>", TWO_WAY)
edge(agent, voice, "<b>3</b> A2A handoff, live audio<br>(public wss, API key)", TWO_WAY + "exitX=1;exitY=0.25;entryX=0;entryY=0.25;")
edge(voice, gpt, "<b>4</b> realtime audio (WebSocket)", TWO_WAY + "exitX=1;exitY=0.3;entryX=0;entryY=0.35;")
edge(LABELS[voice], gw, "<b>5</b> MCP tool calls<br>+ contact id", "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
edge(gw, tools, "<b>6</b>", "exitX=1;exitY=0.92;entryX=0;entryY=0.5;", pts=[(970, 545), (970, 566)])
edge(gw, bmw, "<b>6</b> VPN / Direct Connect", "exitX=1;exitY=0.92;entryX=0;entryY=0.83;", pts=[(970, 545), (970, 640)])

# ---- state and safety loop
edge(gw, ddb, "", MAG + "exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
edge(LABELS[voice], ddb, "", MAG + "exitX=0.85;exitY=1;entryX=0.5;entryY=0;")
edge(LABELS[voice], safety, "caller transcripts", "dashed=1;exitX=1;exitY=0.3;entryX=0;entryY=0.3;")
edge(safety, dec, "caller turn", "dashed=1;exitX=1;exitY=0.54;entryX=0;entryY=0.16;")
edge(dec, safety, "label", "dashed=1;exitX=0;exitY=0.53;entryX=1;entryY=0.9;")
edge(safety, LABELS[voice], "safety_P1 →<br>force P1", "dashed=1;fontSize=10;exitX=0;exitY=0.8;entryX=1;entryY=0.6;")

# ---- escalation path E1..E7
edge(LABELS[voice], cases, "<b>E1</b> create Case +<br>set priority attribute", "exitX=0.15;exitY=1;entryX=0.85;entryY=0;", pts=[(683, 420), (541, 420)])
edge(voice, agent, "<b>E2</b> FINISH ESCALATE", "exitX=0;exitY=0.8;entryX=1;entryY=0.8;")
edge(LABELS[agent], flow, "<b>E3</b> Escalate / Complete", "exitX=0.35;exitY=1;entryX=0.78;entryY=0;", pts=[(471, 445), (339, 445)])
edge(cases, flow, "<b>E4</b> reads", "dashed=1;exitX=0;exitY=0.5;entryX=1;entryY=0.4;")
edge(flow, queues, "<b>E5</b> transfer")
edge(queues, human, "<b>E6</b> next free agent")
edge(LABELS[cases], human, "<b>E7</b> Case opens in<br>agent workspace", "fontSize=10;exitX=0.5;exitY=1;entryX=0.5;entryY=0;")

# ---- failure paths
edge(agent, flow, "A2A failure /<br>unreachable", RED + "exitX=0;exitY=0.9;entryX=0.2;entryY=0;", pts=[(420, 244), (420, 322), (217, 322)])
edge(gpt, voice, "drop / timeout → forced handover:<br>E1 + E2, P3 (a priority already<br>set is kept)", RED + "fontSize=10;exitX=0;exitY=0.8;entryX=1;entryY=0.8;", lx=0.45)

# ---- prototype inset edges
edge(p_browser, p_openai, "WebRTC<br>audio", TWO_WAY + "fontSize=10;exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
edge(p_browser, p_app, "SDP offer · transcripts (SSE)", "fontSize=10;exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
edge(p_app, p_openai, "sideband WebSocket (tools)", TWO_WAY + "fontSize=10;exitX=1;exitY=0.2;entryX=0.5;entryY=1;")
edge(p_env, p_app, "API key", "dashed=1;fontSize=10;exitX=0;exitY=0.5;entryX=1;entryY=0.8;")
edge(p_app, p_back, "MCP (no host port)", "fontSize=10;exitX=0.5;exitY=1;entryX=0.2;entryY=0;")

# ---- notes
text("<b>Prototype → production</b>", 30, 1030, 600, 20, fs=13)
rows = [
    ("Browser + WebRTC", "Amazon Connect call, A2A handoff"),
    ("gpt-realtime via OpenAI API", "gpt-realtime via BMW AI platform"),
    ("realtime.py sideband", "BMW voice agent on ECS Fargate"),
    ("tools.py gate, injected identifiers", "Gateway interceptor + Cedar + DynamoDB"),
    ("Mock MCP backends", "Gateway targets: Lambda, REST, MCP"),
    ("escalate_to_human + /console", "Case + priority → queue → agent workspace"),
    ("Per-turn JSON log", "CloudWatch logs + GenAI observability (prompt, tool, token traces)"),
    ("Text-mode eval (24 calls)", "Same eval gates every release"),
]
html = "<table style='font-size:11px;border-collapse:collapse'>" + "".join(
    f"<tr><td style='padding:1px 6px 1px 0'>{a}</td><td style='padding:1px 6px'>→</td><td>{b}</td></tr>" for a, b in rows) + "</table>"
text(html, 30, 1052, 560, 140, fs=11)
text("<b>Design choices</b><br>"
     "• <b>Speech-to-speech</b>: one model hears the caller's tone and answers in voice – no speech-to-text / text-to-speech chain.<br>"
     "• <b>A2A + BMW AI platform</b>: Connect keeps telephony, queues and Cases; the tested agent, prompt and eval go to production; "
     "every model call our agent makes goes through BMW's enterprise LLM API.<br>"
     "• <b>Hard rules in code</b>: verification gate, 2-attempt lock, injected identifiers, forced P3 on failure, P1 safety backstop. "
     "The model decides answers, empathy and escalation priority; the flow routes by the attribute our code set, not by the Connect AI agent's choice.",
     610, 1030, 560, 160, fs=11)
text("<b>Metrics</b><br>• containment (resolved without a human)<br>• escalation rate by reason<br>• missed / wrong escalations<br>"
     "• P1 time to handover<br>• verification failure rate<br>• time to first audio",
     1200, 1030, 470, 160, fs=11)

xml = ('<mxfile host="drawio"><diagram id="aws" name="AWS production target">'
       '<mxGraphModel dx="1700" dy="1220" grid="0" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1700" pageHeight="1210" math="0" shadow="0">'
       '<root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(cells) + '</root></mxGraphModel></diagram></mxfile>')
open(sys.argv[1], "w").write(xml)
