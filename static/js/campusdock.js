/* CampusDock shared frontend interactions */
document.addEventListener("DOMContentLoaded", () => {
  // Public navbar elevation on scroll
  const navbar = document.querySelector(".cd-navbar");
  if (navbar) {
    const syncNavShadow = () => {
      navbar.classList.toggle("is-scrolled", window.scrollY > 8);
    };
    syncNavShadow();
    window.addEventListener("scroll", syncNavShadow, { passive: true });
  }

  // Collapsible desktop sidebar + mobile off-canvas drawer
  const portal = document.getElementById("cdPortal");
  const collapseBtn = document.getElementById("cdSidebarCollapse");
  const mobileBtn = document.getElementById("cdMobileMenuBtn");
  const backdrop = document.getElementById("cdSidebarBackdrop");

  if (portal) {
    try {
      if (window.innerWidth >= 992 && localStorage.getItem("cd_sidebar_collapsed") === "1") {
        portal.classList.add("is-collapsed");
      }
    } catch (_) {
      // Ignore storage access restrictions
    }

    if (collapseBtn) {
      collapseBtn.addEventListener("click", () => {
        const collapsed = portal.classList.toggle("is-collapsed");
        try {
          localStorage.setItem("cd_sidebar_collapsed", collapsed ? "1" : "0");
        } catch (_) {}
      });
    }

    const closeMobile = () => portal.classList.remove("is-mobile-open");
    if (mobileBtn) {
      mobileBtn.addEventListener("click", () => {
        portal.classList.toggle("is-mobile-open");
      });
    }
    if (backdrop) {
      backdrop.addEventListener("click", closeMobile);
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeMobile();
    });
  }

  // Subtle search form loading feedback (never hides results)
  const searchForm = document.getElementById("cdSearchForm");
  const searchPanel = document.getElementById("cdSearchPanel");
  if (searchForm && searchPanel) {
    searchForm.addEventListener("submit", () => {
      searchPanel.classList.add("is-loading");
    });
  }

  // Gentle scroll reveal for landing page blocks only
  const revealItems = document.querySelectorAll(".cd-reveal");
  if (revealItems.length && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries, obs) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            obs.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08 }
    );
    revealItems.forEach((el) => observer.observe(el));
  } else {
    revealItems.forEach((el) => el.classList.add("is-visible"));
  }
});
