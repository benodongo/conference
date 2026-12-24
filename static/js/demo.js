(() => {
  const clock = document.getElementById("demo-clock");
  const deadline = Date.now() + Number(clock.dataset.seconds) * 1000;
  function tick() {
    const left = Math.ceil((deadline - Date.now()) / 1000);
    if (left <= 0) {
      location.reload();
      return;
    }
    clock.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
    setTimeout(tick, 1000);
  }
  tick();
})();
