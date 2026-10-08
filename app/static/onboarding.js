(() => {
  const dialog = document.getElementById('onboarding');
  const help = document.getElementById('btnHelp');
  const scenes = [...dialog.querySelectorAll('[data-tour-scene]')];
  const pages = [...dialog.querySelectorAll('[data-tour-page]')];
  const next = document.getElementById('tourNext');
  const play = document.getElementById('tourPlay');
  const progress = document.getElementById('tourProgress');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  // This flag contains no file names, cell values, passwords or job metadata.
  const seenKey = 'privacy-filter:tutorial-seen:v1';
  const steps = [
    { title:'엑셀 파일을 선택하세요', description:'.xlsx, .xls 파일을 끌어 놓거나 파일 선택 버튼을 누르세요. 여러 파일도 함께 불러올 수 있습니다.', tip:'암호로 보호된 .xlsx는 파일을 불러온 뒤 암호를 입력합니다.' },
    { title:'바꿀 열을 확인하세요', description:'추천된 열을 확인하고 변환 유형을 선택하세요. 미리보기에서는 원본 값을 일부 가려 보여 줍니다.', tip:'변환하지 않을 열은 ‘변환 안 함’을 선택하고, 확인 후 변환 준비를 누르세요.' },
    { title:'변환하고 내려받으세요', description:'선택된 파일 모두 변환을 누르면 가명 변환이 시작됩니다. 완료된 파일은 다운로드 버튼으로 받을 수 있습니다.', tip:'완료된 결과가 여러 개라면 ZIP으로 한 번에 내려받을 수 있습니다.' }
  ];
  let step = 0;
  let timer;
  let playing = false;
  let returnFocus;

  function stop() {
    clearTimeout(timer);
    playing = false;
    dialog.classList.remove('is-playing');
    dialog.classList.add('is-paused');
    play.textContent = '자동 재생';
    play.setAttribute('aria-label', '사용법 애니메이션 자동 재생');
    play.setAttribute('aria-pressed', 'false');
  }

  function schedule() {
    clearTimeout(timer);
    dialog.classList.remove('is-playing');
    void progress.offsetWidth;
    dialog.classList.add('is-playing');
    timer = setTimeout(() => {
      if (!dialog.open || !playing) return;
      if (step < steps.length - 1) showStep(step + 1);
      else stop();
    }, 7000);
  }

  function showStep(index) {
    step = index;
    const content = steps[step];
    document.getElementById('tourTitle').textContent = content.title;
    document.getElementById('tourDescription').textContent = content.description;
    document.getElementById('tourTip').textContent = content.tip;
    document.getElementById('tourCounter').textContent = `사용법 안내 · ${step + 1} / ${steps.length}`;
    scenes.forEach((scene, index) => { scene.hidden = index !== step; });
    pages.forEach((page, index) => {
      if (index === step) page.setAttribute('aria-current', 'step');
      else page.removeAttribute('aria-current');
    });
    document.getElementById('tourNextLabel').textContent = step === steps.length - 1 ? '시작하기' : '다음 단계';
    if (playing) schedule();
  }

  function start() {
    if (reducedMotion.matches) return;
    playing = true;
    dialog.classList.remove('is-paused');
    play.textContent = 'Ⅱ 일시정지';
    play.setAttribute('aria-label', '사용법 애니메이션 일시정지');
    play.setAttribute('aria-pressed', 'true');
    schedule();
  }

  function open() {
    if (dialog.open) return;
    returnFocus = document.activeElement;
    stop();
    play.hidden = reducedMotion.matches;
    showStep(0);
    dialog.showModal();
    document.documentElement.classList.add('tour-open');
    if (!reducedMotion.matches) start();
  }

  function close() { if (dialog.open) dialog.close(); }

  dialog.addEventListener('close', () => {
    stop();
    document.documentElement.classList.remove('tour-open');
    try { localStorage.setItem(seenKey, '1'); } catch { /* The tour also works when browser storage is blocked. */ }
    const target = returnFocus && returnFocus !== document.body && returnFocus.isConnected ? returnFocus : document.getElementById('drop');
    target.focus({ preventScroll:true });
  });
  dialog.addEventListener('cancel', () => stop());
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
  });
  dialog.querySelectorAll('[data-tour-close]').forEach(button => button.addEventListener('click', close));
  pages.forEach((page, index) => page.addEventListener('click', () => { stop(); showStep(index); }));
  next.addEventListener('click', () => {
    if (step === steps.length - 1) close();
    else { stop(); showStep(step + 1); }
  });
  play.addEventListener('click', () => {
    if (playing) stop();
    else { if (step === steps.length - 1) showStep(0); start(); }
  });
  help.addEventListener('click', open);
  reducedMotion.addEventListener('change', () => {
    play.hidden = reducedMotion.matches;
    if (reducedMotion.matches) stop();
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden && dialog.open) stop(); });
  play.hidden = reducedMotion.matches;
  let seen = false;
  try { seen = localStorage.getItem(seenKey) === '1'; } catch { /* Default to showing the guide. */ }
  if (!seen) open();
})();
