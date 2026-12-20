function setupMobileMenu() {
    const menuButton = document.querySelector('.menu-icon');
    const navLinks = document.getElementById('nav-menu');

    if (menuButton && navLinks) {
      menuButton.addEventListener('click', () => {
        navLinks.classList.toggle('is-active');
        const isExpanded = menuButton.getAttribute('aria-expanded') === 'true' || false;
        menuButton.setAttribute('aria-expanded', !isExpanded);
      });
    }
  }

  document.addEventListener('DOMContentLoaded', setupMobileMenu);
