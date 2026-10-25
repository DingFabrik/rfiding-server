const isMac = navigator.platform.toUpperCase().includes('MAC');

function isTyping(target) {
    return target.isContentEditable || target.closest('input, textarea, select') !== null;
}

document.addEventListener('keydown', (event) => {
    const isModifierPressed = isMac ? event.metaKey : event.ctrlKey;
    if (isModifierPressed && event.key === 'k') {
        event.preventDefault();
        openModal('searchUniversalModal');
        return;
    }

    // Single-key shortcuts: any element with data-shortcut="<key>" gets clicked.
    if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) {
        return;
    }
    if (isTyping(event.target) || document.querySelector('dialog[open]')) {
        return;
    }
    const element = document.querySelector('[data-shortcut="' + CSS.escape(event.key.toLowerCase()) + '"]');
    if (!element || element.getAttribute('aria-disabled') === 'true' || element.classList.contains('btn-disabled')) {
        return;
    }
    event.preventDefault();
    element.click();
});
