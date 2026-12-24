/* Крок — клієнтські сценарії */
document.addEventListener('DOMContentLoaded', () => {

    // 1. Мобільне меню (бургер)
    const burger = document.getElementById('burger');
    const nav = document.getElementById('nav');
    if (burger) {
        burger.addEventListener('click', () => nav.classList.toggle('is-open'));
    }

    // 2. Закриття flash-повідомлень (та автоматичне через 5 с)
    document.querySelectorAll('.flash').forEach((flash) => {
        const close = () => flash.remove();
        flash.querySelector('.flash__close').addEventListener('click', close);
        setTimeout(close, 5000);
    });

    // 3. Кнопка «Нагору»
    const toTop = document.getElementById('toTop');
    window.addEventListener('scroll', () => {
        toTop.classList.toggle('is-visible', window.scrollY > 400);
    });
    toTop.addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));

    // 4. Автоматичне застосування фільтрів каталогу
    document.querySelectorAll('.js-autosubmit').forEach((el) => {
        el.addEventListener('change', () => document.getElementById('filters').submit());
    });

    // 5. Анімація смуг прогресу під час завантаження сторінки
    document.querySelectorAll('.progress__bar span').forEach((bar) => {
        const width = bar.style.width;
        bar.style.width = '0';
        requestAnimationFrame(() => setTimeout(() => { bar.style.width = width; }, 50));
    });

    // 6. Вибір оцінки зірочками у формі відгуку
    const stars = document.querySelectorAll('#stars .star');
    const ratingInput = document.getElementById('ratingInput');
    const paintStars = (value) => {
        stars.forEach((s) => s.classList.toggle('is-active', Number(s.dataset.value) <= value));
    };
    stars.forEach((star) => {
        star.addEventListener('mouseenter', () => paintStars(Number(star.dataset.value)));
        star.addEventListener('mouseleave', () => paintStars(Number(ratingInput.value)));
        star.addEventListener('click', () => {
            ratingInput.value = star.dataset.value;
            paintStars(Number(star.dataset.value));
        });
    });
    const reviewForm = document.querySelector('.review-form');
    if (reviewForm) {
        reviewForm.addEventListener('submit', (e) => {
            if (Number(ratingInput.value) === 0) {
                e.preventDefault();
                alert('Оберіть оцінку від 1 до 5 зірочок.');
            }
        });
    }

    // 7. Перевірка форми реєстрації на стороні клієнта
    const registerForm = document.getElementById('registerForm');
    if (registerForm) {
        registerForm.addEventListener('submit', (e) => {
            const f = registerForm.elements;
            const error = document.getElementById('formError');
            let msg = '';
            if (f.username.value.trim().length < 3) msg = "Ім'я користувача — щонайменше 3 символи.";
            else if (!/^\S+@\S+\.\S+$/.test(f.email.value)) msg = 'Вкажіть коректну електронну адресу.';
            else if (f.password.value.length < 6) msg = 'Пароль — щонайменше 6 символів.';
            else if (f.password.value !== f.password2.value) msg = 'Паролі не збігаються.';
            if (msg) {
                e.preventDefault();
                error.textContent = msg;
            }
        });
    }

    // 8. Підтвердження видалення в адмін-панелі
    document.querySelectorAll('.js-confirm').forEach((form) => {
        form.addEventListener('submit', (e) => {
            if (!confirm(form.dataset.confirm)) e.preventDefault();
        });
    });
});
