(() => {
  document.addEventListener("DOMContentLoaded", async () => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("auth") !== "success") return;

    const user = await (API.sessionReady || API.getProfile().catch(() => null));
    const main = document.querySelector("main");
    const provider = { google: "Google", facebook: "Facebook" }[params.get("provider")] || "mạng xã hội";
    if (main) {
      const message = document.createElement("div");
      message.className = `alert alert-${user ? "success" : "warning"} mt-3`;
      message.setAttribute("role", "status");
      if (!user) {
        message.textContent = "Chưa thể xác minh phiên đăng nhập. Vui lòng thử đăng nhập lại.";
      } else if (params.get("result") === "linked") {
        message.textContent = `Đã liên kết ${provider} với tài khoản ${user.name}.`;
      } else {
        message.textContent = `Đăng nhập ${provider} thành công! Xin chào ${user.name}.`;
      }
      main.prepend(message);
    }

    for (const key of ["auth", "provider", "result"]) params.delete(key);
    const query = params.toString();
    const cleanUrl = window.location.pathname + (query ? "?" + query : "") + window.location.hash;
    window.history.replaceState({}, "", cleanUrl);
  });
})();
