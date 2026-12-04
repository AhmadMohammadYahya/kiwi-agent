/**
 * Vanguard Trades - Script
 * Minimalist, Accessible Client Interactions
 * Strictly no emojis
 */

document.addEventListener('DOMContentLoaded', () => {
    // 1. Dynamic Year
    const yearSpan = document.getElementById('currentYear');
    if (yearSpan) {
        yearSpan.textContent = new Date().getFullYear();
    }

    // 2. Mobile Menu Toggle
    const menuToggle = document.getElementById('menuToggle');
    const mainNav = document.getElementById('mainNav');

    if (menuToggle && mainNav) {
        menuToggle.addEventListener('click', () => {
            const isExpanded = menuToggle.getAttribute('aria-expanded') === 'true';
            menuToggle.setAttribute('aria-expanded', !isExpanded);
            mainNav.classList.toggle('active');
        });

        // Close mobile nav when clicking a link
        mainNav.querySelectorAll('a').forEach(link => {
            link.addEventListener('click', () => {
                if (window.innerWidth <= 768) {
                    mainNav.classList.remove('active');
                    menuToggle.setAttribute('aria-expanded', 'false');
                }
            });
        });
    }

    // 3. Service Booking Form Validation & Submission
    const serviceForm = document.getElementById('serviceForm');
    const formFeedback = document.getElementById('formFeedback');

    if (serviceForm) {
        serviceForm.addEventListener('submit', (e) => {
            e.preventDefault();

            // Clear previous errors and feedback
            clearErrors();
            formFeedback.className = 'form-feedback';
            formFeedback.textContent = '';
            formFeedback.style.display = 'none';

            let isValid = true;

            const fullName = document.getElementById('fullName');
            const phone = document.getElementById('phone');
            const email = document.getElementById('email');
            const serviceType = document.getElementById('serviceType');
            const address = document.getElementById('address');
            const description = document.getElementById('description');

            // Name check
            if (!fullName.value.trim()) {
                showError('nameError', '[!] Name is required.');
                isValid = false;
            }

            // Phone check
            const phoneVal = phone.value.trim();
            const phonePattern = /^[\d\s()+-]{7,}$/;
            if (!phoneVal) {
                showError('phoneError', '[!] Phone number is required.');
                isValid = false;
            } else if (!phonePattern.test(phoneVal)) {
                showError('phoneError', '[!] Invalid phone format.');
                isValid = false;
            }

            // Email check
            const emailVal = email.value.trim();
            const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
            if (!emailVal) {
                showError('emailError', '[!] Email address is required.');
                isValid = false;
            } else if (!emailPattern.test(emailVal)) {
                showError('emailError', '[!] Invalid email format.');
                isValid = false;
            }

            // Service type check
            if (!serviceType.value) {
                showError('serviceError', '[!] Please select a trade discipline.');
                isValid = false;
            }

            // Address check
            if (!address.value.trim()) {
                showError('addressError', '[!] Property address is required.');
                isValid = false;
            }

            // Description check
            if (!description.value.trim()) {
                showError('descError', '[!] Please describe the work scope.');
                isValid = false;
            }

            if (!isValid) {
                return;
            }

            // Simulated submission
            const submitBtn = document.getElementById('submitBtn');
            const originalText = submitBtn.textContent;
            submitBtn.disabled = true;
            submitBtn.textContent = 'TRANSMITTING REQUEST...';

            setTimeout(() => {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText;

                const trackingNumber = 'VG-' + Math.floor(100000 + Math.random() * 900000);
                formFeedback.className = 'form-feedback success';
                formFeedback.innerHTML = `
                    <strong>DISPATCH CONFIRMATION [${trackingNumber}]</strong><br>
                    Request received. Our duty manager will review your submission and contact you at ${escapeHtml(phoneVal)} within our standard response window.
                `;
                formFeedback.style.display = 'block';
                serviceForm.reset();
            }, 650);
        });
    }

    // 4. Scroll Reveal Animations (Fade In & Slides)
    const revealElements = document.querySelectorAll('.reveal, .reveal-left, .reveal-right');
    if ('IntersectionObserver' in window) {
        const revealObserver = new IntersectionObserver((entries, observer) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    entry.target.classList.add('is-visible');
                    observer.unobserve(entry.target);
                }
            });
        }, {
            root: null,
            threshold: 0.12,
            rootMargin: '0px 0px -40px 0px'
        });

        revealElements.forEach(el => revealObserver.observe(el));
    } else {
        revealElements.forEach(el => el.classList.add('is-visible'));
    }

    function showError(elementId, message) {
        const errEl = document.getElementById(elementId);
        if (errEl) {
            errEl.textContent = message;
        }
    }

    function clearErrors() {
        document.querySelectorAll('.field-error').forEach(el => {
            el.textContent = '';
        });
    }

    function escapeHtml(string) {
        return String(string).replace(/[&<>"']/g, function (s) {
            return {
                '&': '&amp;',
                '<': '&lt;',
                '>': '&gt;',
                '"': '&quot;',
                "'": '&#39;'
            }[s];
        });
    }
});
