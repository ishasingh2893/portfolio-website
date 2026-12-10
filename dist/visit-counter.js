// Set this to the HTTPS URL of the deployed AWS HTTP API.
const VISIT_API_URL = "https://1kca82pqzk.execute-api.us-east-2.amazonaws.com/visit";

if (VISIT_API_URL && location.protocol === "https:") {
  const page = location.pathname.slice(0, 200) || "/";
  const sessionId = (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`).replace(/[^A-Za-z0-9_-]/g, "");
  let activeSeconds = 0;
  let lastTick = Date.now();
  let visible = !document.hidden;
  const elapsed = () => Math.min(86400, Math.floor(activeSeconds + (visible ? (Date.now() - lastTick) / 1000 : 0)));
  const send = (event, durationSeconds = 0) => fetch(VISIT_API_URL, {
    method: "POST", mode: "cors", headers: { "Content-Type": "text/plain" },
    body: JSON.stringify({ page, sessionId, event, durationSeconds }), keepalive: true
  }).catch(() => {});
  send("start");
  const updateVisibility = () => {
    const now = Date.now();
    if (visible) activeSeconds += (now - lastTick) / 1000;
    visible = !document.hidden;
    lastTick = now;
    if (visible) send("heartbeat", elapsed());
  };
  document.addEventListener("visibilitychange", updateVisibility);
  const heartbeat = setInterval(() => send("heartbeat", elapsed()), 15000);
  window.addEventListener("pagehide", () => {
    clearInterval(heartbeat);
    send("end", elapsed());
  }, { once: true });
}
