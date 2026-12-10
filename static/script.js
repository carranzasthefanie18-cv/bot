const currentAgent = window.FIXED_AGENT || "agente1";
let history = [];

const chatBox = document.getElementById("chat-box");
const form = document.getElementById("chat-form");
const input = document.getElementById("message-input");
const resetBtn = document.getElementById("reset-btn");

function formatBotMessage(text) {
  if (!text) return "";

  const escaped = String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

  return escaped
    .replace(/\*\*(.+?)\*\*/gs, "<strong>$1</strong>")
    .replace(/(^|\n)\s*\*\s+/g, "$1• ")
    .replace(/\*([^*\n]+)\*/g, "$1")
    .replace(/\n/g, "<br>");
}

function renderHistory() {
  chatBox.innerHTML = "";
  for (const m of history) {
    const div = document.createElement("div");
    div.className = `msg ${m.role}`;
    if (m.role === "bot") {
      div.innerHTML = formatBotMessage(m.text);
    } else {
      div.textContent = m.text;
    }
    chatBox.appendChild(div);
  }
  chatBox.scrollTop = chatBox.scrollHeight;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;

  history.push({ role: "user", text });
  renderHistory();
  input.value = "";

  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agent: currentAgent, message: text }),
  });
  const data = await res.json();

  const replyText = data.reply
    ? data.reply
    : `Error: ${data.error || "No se pudo obtener respuesta"}`;
  history.push({ role: "bot", text: replyText });
  renderHistory();
});

resetBtn.addEventListener("click", async () => {
  await fetch("/api/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agent: currentAgent }),
  });
  history = [];
  renderHistory();
});