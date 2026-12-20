// Call page: WebRTC audio to OpenAI, everything else through our server.
// The browser opens NO data channel, so it cannot send events to the model.

const $ = (id) => document.getElementById(id);
let pc = null, mic = null, events = null, sessionId = null;
let audioCtx = null, meterFrame = 0;

function setStatus(text) {
  $("status").textContent = text;
  $("status").dataset.state = text === "connected" ? "live" : text.startsWith("error") ? "error" : "";
}

function setCallButton(live) {
  $("callBtn").classList.toggle("live", live);
  $("callLabel").textContent = live ? "End call" : "Start call";
}

// Mic level bars: read locally from the mic stream, nothing is sent anywhere.
function startMeter(stream) {
  audioCtx = new AudioContext();
  audioCtx.resume();  // some browsers start it suspended, which would leave the bars flat
  const analyser = audioCtx.createAnalyser();
  analyser.fftSize = 512;
  audioCtx.createMediaStreamSource(stream).connect(analyser);
  const samples = new Uint8Array(analyser.fftSize);
  const bars = [...document.querySelectorAll(".bars span")];
  const shape = [0.5, 0.8, 1, 0.8, 0.5];
  $("meter").hidden = false;
  (function draw() {
    analyser.getByteTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, v) => sum + (v - 128) ** 2, 0) / samples.length) / 128;
    const level = Math.min(1, rms * 8);  // speech is quiet on a 0..1 scale, so boost it
    bars.forEach((bar, i) => { bar.style.transform = `scaleY(${0.2 + 0.8 * level * shape[i]})`; });
    meterFrame = requestAnimationFrame(draw);
  })();
}

function stopMeter() {
  cancelAnimationFrame(meterFrame);
  if (audioCtx) audioCtx.close();
  audioCtx = null;
  $("meter").hidden = true;
}

function addLine(role, text) {
  const div = document.createElement("div");
  div.className = "line " + role;
  div.textContent = text;  // the Caller/Agent label comes from CSS
  $("transcript").appendChild(div);
  div.scrollIntoView({ block: "end" });
}

function addTool(ev) {
  const li = document.createElement("li");
  li.innerHTML = `<b></b> <code></code><pre></pre>`;
  li.querySelector("b").textContent = ev.name;
  li.querySelector("code").textContent = JSON.stringify(ev.args);
  li.querySelector("pre").textContent = JSON.stringify(ev.result, null, 1);
  $("tools").appendChild(li);
  $("toolCount").textContent = $("tools").children.length;
}

// Right panel tabs: demo customers / tool calls.
function showTab(tab) {
  for (const t of document.querySelectorAll('[role="tab"]')) {
    const on = t === tab;
    t.setAttribute("aria-selected", on);
    $(t.getAttribute("aria-controls")).hidden = !on;
  }
}
for (const t of document.querySelectorAll('[role="tab"]')) t.onclick = () => showTab(t);

function setTextEnabled(on) { $("textInput").disabled = !on; $("textBtn").disabled = !on; }

async function startCall() {
  setStatus("connecting…");
  $("transcript").innerHTML = ""; $("tools").innerHTML = ""; $("toolCount").textContent = "";
  pc = new RTCPeerConnection();
  pc.ontrack = (e) => { $("agentAudio").srcObject = e.streams[0]; };
  // Echo cancellation keeps the agent from hearing (and interrupting) itself on laptop speakers.
  mic = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  pc.addTrack(mic.getTracks()[0]);
  startMeter(mic);
  await pc.setLocalDescription(await pc.createOffer());

  const r = await fetch("/api/calls", { method: "POST", body: pc.localDescription.sdp,
                                        headers: { "Content-Type": "application/sdp" } });
  if (!r.ok) { setStatus("error: " + (await r.text())); stopCall(); return; }
  const { session_id, sdp } = await r.json();
  sessionId = session_id;
  await pc.setRemoteDescription({ type: "answer", sdp });

  events = new EventSource(`/api/calls/${sessionId}/events`);
  events.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "transcript") addLine(ev.role, ev.text);
    else if (ev.type === "tool") addTool(ev);
    else if (ev.type === "status") {
      setStatus(ev.text);
      setTextEnabled(ev.text === "connected");
      if (ev.text === "ended") stopCall();
    }
  };
  setCallButton(true);
}

function stopCall() {
  // Tell the server to end the call at OpenAI (only while it is still live).
  if (pc && sessionId && $("status").textContent !== "ended") {
    fetch(`/api/calls/${sessionId}/hangup`, { method: "POST" });
  }
  if (events) events.close();
  stopMeter();
  if (mic) mic.getTracks().forEach((t) => t.stop());
  if (pc) pc.close();
  pc = mic = events = null;
  setTextEnabled(false);
  setCallButton(false);
  if ($("status").textContent !== "ended" && !$("status").textContent.startsWith("error")) setStatus("idle");
}

$("callBtn").onclick = () => (pc ? stopCall() : startCall().catch((e) => { setStatus("error: " + e); stopCall(); }));

$("textForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("textInput").value.trim();
  if (!text || !sessionId) return;
  $("textInput").value = "";
  await fetch(`/api/calls/${sessionId}/text`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
  });
};
