(() => {
    const root = document.documentElement;
    const system = window.matchMedia('(prefers-color-scheme: dark)');
    let preference;
    try {
        preference = localStorage.getItem('deltacrown:theme');
    } catch {
        preference = null;
    }
    function apply() {
        const dark = preference === 'dark' || (preference === 'system' && system.matches);
        root.dataset.workspaceTheme = dark ? 'dark' : 'light';
        root.classList.toggle('dark', dark);
    }
    apply();
    if (preference === 'system') system.addEventListener('change', apply);
})();
