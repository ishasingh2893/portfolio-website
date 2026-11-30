// Set this to the HTTPS URL of the deployed AWS HTTP API.
const VISIT_API_URL = "https://1kca82pqzk.execute-api.us-east-2.amazonaws.com/visit";

if (VISIT_API_URL && location.protocol === "https:") {
  const page = location.pathname.slice(0, 200) || "/";
  fetch(VISIT_API_URL, {
    method: "POST",
    mode: "cors",
    headers: { "Content-Type": "text/plain" },
    body: JSON.stringify({ page }),
    keepalive: true
  }).catch(() => {});
}
