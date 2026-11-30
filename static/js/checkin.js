(() => {
  const desk = document.querySelector("#checkin-desk");
  if (!desk) return;
  const status = document.querySelector("#desk-status");
  const count = document.querySelector("#queue-count");
  const input = document.querySelector("#desk-token");
  const results = document.querySelector("#desk-results");
  const key = desk.dataset.storageKey;
  let queue = [];
  let storageAvailable = true;
  let syncing = false;
  let stream = null;
  let cameraTimer = null;
  const show = (message) => { status.textContent = message; };
  try {
    const stored = JSON.parse(sessionStorage.getItem(key) || "[]");
    if (!Array.isArray(stored) || stored.length > 50 || stored.some(item => typeof item.token !== "string" || typeof item.session !== "string")) {
      throw new Error("Invalid stored queue.");
    }
    queue = stored;
  } catch (error) {
    storageAvailable = false;
    show("Local queue storage cannot be read. Clear the queue to reset it before continuing.");
    console.error("Check-in queue unavailable.", error);
  }
  const save = () => {
    count.textContent = String(queue.length);
    try {
      sessionStorage.setItem(key, JSON.stringify(queue));
    } catch (error) {
      storageAvailable = false;
      show("Queue is in memory only: local persistence failed. Keep this page open and synchronize now.");
      console.error("Could not persist check-in queue.", error);
    }
  };
  count.textContent = String(queue.length);
  const add = (token) => {
    if (!storageAvailable || syncing) {
      show("Reset unavailable storage or finish synchronization before adding another scan.");
      return;
    }
    if (queue.length >= 50) { show("Queue is full. Synchronize before adding more scans."); return; }
    const session = document.querySelector("#desk-session").value;
    if (!token.trim() || token.length > 500) { show("Enter a credential of at most 500 characters."); return; }
    if (queue.some(item => item.token === token.trim() && item.session === session)) {
      show("This credential is already queued for the selected destination.");
      return;
    }
    queue.push({ token: token.trim(), session });
    save();
    if (storageAvailable) show("Credential queued locally, not yet checked in. Select Sync with server to confirm.");
    input.value = "";
    input.focus();
  };
  document.querySelector("#desk-form").addEventListener("submit", (event) => {
    event.preventDefault();
    add(input.value);
  });
  document.querySelector("#clear-queue").addEventListener("click", () => {
    if (syncing) return;
    queue = [];
    storageAvailable = true;
    save();
    if (storageAvailable) show("Local queue cleared.");
    results.replaceChildren();
  });
  document.querySelector("#sync-queue").addEventListener("click", async () => {
    if (!queue.length || syncing) { show("No pending credentials, or synchronization is already running."); return; }
    syncing = true;
    const groups = new Map();
    for (const item of queue) {
      if (!groups.has(item.session)) groups.set(item.session, []);
      groups.get(item.session).push(item);
    }
    results.replaceChildren();
    try {
      for (const [session, items] of groups) {
        const response = await fetch(desk.dataset.endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": desk.querySelector("[name=csrfmiddlewaretoken]").value },
          body: JSON.stringify({ tokens: items.map(item => item.token), session }),
        });
        if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) {
          throw new Error(`Server did not confirm this batch (HTTP ${response.status}). Check connectivity and sign-in.`);
        }
        const payload = await response.json();
        if (!Array.isArray(payload.results) || payload.results.length !== items.length) {
          throw new Error("The server returned an invalid result batch.");
        }
        payload.results.forEach((result, index) => {
          const entry = document.createElement("li");
          entry.textContent = result.ok ? result.message : `Not checked in: ${result.error}`;
          results.append(entry);
          if (result.ok) queue = queue.filter(item => item !== items[index]);
        });
        save();
      }
      show(`${queue.length} unconfirmed credentials remain. Failed credentials stay queued until corrected or cleared.`);
    } catch (error) {
      show(`${error.message} Unconfirmed credentials remain queued. If a response was lost, verify attendance before retrying.`);
    } finally {
      syncing = false;
    }
  });
  const video = document.querySelector("#scanner-video");
  const stopCamera = () => {
    clearTimeout(cameraTimer);
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    video.hidden = true;
  };
  document.querySelector("#stop-camera").addEventListener("click", stopCamera);
  document.querySelector("#start-camera").addEventListener("click", async () => {
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
      show("This browser does not support native camera QR detection. Use a USB scanner or paste a credential.");
      return;
    }
    stopCamera();
    try {
      const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      video.srcObject = stream;
      video.hidden = false;
      await video.play();
      const scan = async () => {
        if (!stream) return;
        try {
          const codes = await detector.detect(video);
          if (codes.length) { add(codes[0].rawValue); stopCamera(); return; }
          cameraTimer = setTimeout(scan, 300);
        } catch (error) {
          stopCamera();
          show(`Camera detection failed: ${error.message}. Use manual entry.`);
        }
      };
      scan();
    } catch (error) {
      stopCamera();
      show(`Camera unavailable: ${error.message}. Use manual entry.`);
    }
  });
  window.addEventListener("pagehide", stopCamera);
})();
