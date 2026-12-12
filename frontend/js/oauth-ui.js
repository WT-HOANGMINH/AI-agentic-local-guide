
/*
  DaNang Guide - Session UI
*/

(() => {
  const CFG = window.LOCAL_GUIDE_CONFIG || {};

  const BACKEND_URL = (
    CFG.API_BASE || window.location.origin
  ).replace(/\/$/, "");

  const TOKEN_KEY = CFG.TOKEN_KEY || "localguide_token";

  // =====================================
  // LAY THONG TIN NGUOI DUNG
  // =====================================

  async function getCurrentUser() {
    const token = localStorage.getItem(TOKEN_KEY);

    const headers = {
      Accept: "application/json"
    };

    // Dang nhap email van su dung Bearer token
    if (token && token !== "demo-token") {
      headers.Authorization = `Bearer ${token}`;
    }

    const response = await fetch(
      `${BACKEND_URL}/auth/me`,
      {
        method: "GET",
        headers,
        credentials: "include",
        cache: "no-store"
      }
    );

    if (!response.ok) {
      if (response.status === 401 || response.status === 403) {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem("lg_current_user");
      }

      return null;
    }

    const data = await response.json();

    if (!data.id || !data.email) {
      return null;
    }

    const user = {
      id: data.id,
      name: data.username || data.name || data.email,
      email: data.email,
      role: data.role || "user"
    };

    localStorage.setItem(
      "lg_current_user",
      JSON.stringify(user)
    );

    return user;
  }

  // =====================================
  // TIM LINK MENU
  // =====================================

  function findNavLink(nav, filename) {
    return [...nav.querySelectorAll("a[href]")].find(link => {
      const url = new URL(link.href, window.location.href);

      return url.pathname.split("/").pop() === filename;
    });
  }

  // =====================================
  // DANG XUAT
  // =====================================

  async function logout() {
    const response = await fetch(
      `${BACKEND_URL}/auth/logout`,
      {
        method: "POST",
        credentials: "include"
      }
    );

    if (!response.ok) {
      throw new Error("Backend khong the dang xuat.");
    }

    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem("lg_current_user");
    sessionStorage.removeItem("danang_oauth_user");

    window.location.replace("login.html");
  }

  // =====================================
  // CAP NHAT THANH MENU
  // =====================================

  function updateNavbar(user) {
    const nav = document.getElementById("site-nav");

    if (!nav) return false;

    const loginLink = findNavLink(nav, "login.html");
    const registerLink = findNavLink(nav, "register.html");

    if (!loginLink || !registerLink) {
      return false;
    }

    const username = document.createElement("span");

    username.className = "fw-semibold";
    username.style.color = "#116b61";
    username.textContent = "👤 " + user.name;

    loginLink.replaceWith(username);

    registerLink.textContent = "Đăng xuất";
    registerLink.href = "#";

    registerLink.addEventListener("click", async (event) => {
      event.preventDefault();

      try {
        await logout();
      } catch (error) {
        console.error("Logout error:", error);
        alert("Không thể đăng xuất. Vui lòng thử lại.");
      }
    });

    return true;
  }

  // =====================================
  // KHOI TAO
  // =====================================

  document.addEventListener("DOMContentLoaded", async () => {
    try {
      const user = await getCurrentUser();

      if (!user) {
        sessionStorage.removeItem("danang_oauth_user");
        return;
      }

      sessionStorage.setItem(
        "danang_oauth_user",
        JSON.stringify(user)
      );

      if (!updateNavbar(user)) {
        const nav = document.getElementById("site-nav");

        if (nav) {
          const observer = new MutationObserver(() => {
            if (updateNavbar(user)) {
              observer.disconnect();
            }
          });

          observer.observe(nav, {
            childList: true,
            subtree: true
          });
        }
      }
    } catch (error) {
      console.error("Session verification error:", error);
      sessionStorage.removeItem("danang_oauth_user");
    }
  });
})();
