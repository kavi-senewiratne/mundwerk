// Mach das! – Mikrofon-Freigabe aus einem normalen Tab (in der Seitenleiste verwirft Chrome die Nachfrage).
const $ = (id) => document.getElementById(id);

async function ask() {
  $("err").hidden = true;
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: true });
    s.getTracks().forEach((t) => t.stop());
    $("ok").hidden = false;
    $("ask").disabled = true;
  } catch (e) {
    $("err").hidden = false;
    $("err").textContent = `Nicht freigegeben: ${e.name} – ${e.message}`;
  }
}

$("ask").addEventListener("click", ask);

(async () => {
  try {
    const st = await navigator.permissions.query({ name: "microphone" });
    if (st.state === "granted") {
      $("ok").hidden = false;
      $("ask").disabled = true;
    }
  } catch (_) {}
})();
