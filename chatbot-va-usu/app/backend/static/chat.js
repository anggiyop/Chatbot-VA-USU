const chatEl = document.getElementById("chat");
const inputEl = document.getElementById("input");
const sendBtn = document.getElementById("send");
const clearBtn = document.getElementById("btn-clear");

function esc(s) {
  return s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function addBubble(role, text, extra="") {
  const row = document.createElement("div");
  row.className = `row ${role}`;
  const bubble = document.createElement("div");
  bubble.className = `bubble ${extra}`;
  bubble.innerHTML = esc(text).replace(/\n/g, "<br/>");
  row.appendChild(bubble);
  chatEl.appendChild(row);
  chatEl.scrollTop = chatEl.scrollHeight;
  return row;
}

async function sendMessage() {
  const message = inputEl.value.trim();
  if (!message) return;

  inputEl.value = "";
  inputEl.style.height = "auto";

  addBubble("user", message);

  const typingRow = addBubble("assistant", "Sedang mengetik…", "typing");
  sendBtn.disabled = true;

  try {
    const res = await fetch("/chat", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({ message })
    });

    const data = await res.json();
    typingRow.remove();

    const intent = data.intent ? ` (${data.intent})` : "";
    const reply = (data.answer ?? "(Tidak ada respons)") + intent;

    addBubble("assistant", reply);
  } catch (e) {
    typingRow.remove();
    addBubble("assistant", "Terjadi error memanggil backend.", "error");
  } finally {
    sendBtn.disabled = false;
    inputEl.focus();
  }
}

sendBtn.addEventListener("click", sendMessage);
inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});

inputEl.addEventListener("input", () => {
  inputEl.style.height = "auto";
  inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
});

clearBtn.addEventListener("click", () => {
  chatEl.innerHTML = "";
  inputEl.focus();
});

addBubble("assistant", "Halo. Silakan tanyakan SOP/FAQ/kalender/dosen.");
