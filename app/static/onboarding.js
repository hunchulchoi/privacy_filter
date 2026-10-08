(() => {
  const artwork = document.getElementById('walkthroughArt');
  document.querySelectorAll('[data-walkthrough-visual]').forEach(visual => {
    visual.append(artwork.content.cloneNode(true));
  });
  const dialog = document.getElementById('onboarding');
  const help = document.getElementById('btnHelp');
  const scenes = [...dialog.querySelectorAll('[data-tour-scene]')];
  const pages = [...dialog.querySelectorAll('[data-tour-page]')];
  const next = document.getElementById('tourNext');
  const play = document.getElementById('tourPlay');
  const progress = document.getElementById('tourProgress');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  // This flag contains no file names, cell values, passwords or job metadata.
  const seenKey = 'privacy-filter:tutorial-seen:v2';
  const steps = [
    { title:'파일을 선택하세요', description:'.xlsx / .xls 파일을 끌어 놓거나 선택하세요. 파일당 20MB, 최대 20개까지 함께 불러올 수 있습니다.', tip:'파일과 암호는 서버로 전송되지 않고 내 브라우저에서만 처리됩니다.' },
    { title:'열을 자동으로 찾아요', description:'이름·전화번호·주소·이메일·주민번호·계좌번호·상호명·금액 열을 자동 추천합니다. 필요하면 직접 바꿀 수 있습니다.', tip:'변환하지 않을 열은 ‘변환 안 함’을 선택하세요.' },
    { title:'미리보고 확정하세요', description:'원본 값을 일부 가린 미리보기로 변환할 열을 확인하세요. 확인을 마치면 ‘변환 준비’를 눌러 확정합니다.', tip:'미리보기는 변환 대상 확인용입니다. 가명으로 바뀐 값은 결과 파일에서 확인하세요.' },
    { title:'변환하고 내려받으세요', description:'‘선택된 파일 모두 변환’을 누르세요. 완료된 파일은 각각 받거나 ZIP으로 한 번에 내려받을 수 있습니다.', tip:'가명 변환과 ZIP 생성도 내 기기에서 처리합니다. 파일을 서버로 보내지 않습니다.' }
  ];
  const guideDescriptions = [
    '.xlsx / .xls 파일을 끌어 놓거나 선택하세요. 파일당 20MB, 최대 20개를 지원합니다.',
    '개인정보 열을 자동 추천합니다. 변환할 열과 유형을 확인하고 필요하면 바꾸세요.',
    '마스킹된 미리보기로 변환할 열을 확인한 뒤 ‘변환 준비’를 누르세요.',
    '변환을 실행한 후 파일별로 받거나 ZIP으로 한 번에 내려받으세요.'
  ];
  let step = 0;
  let timer;
  let playing = false;
  let returnFocus;

  function stop() {
    clearTimeout(timer);
    playing = false;
    dialog.classList.remove('is-playing');
    dialog.classList.add('is-static');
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
    }, 8000);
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
    dialog.classList.remove('is-static');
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

  // The main guide uses the same four illustrations without opening the dialog.
  const guide = document.querySelector('.visual-guide');
  const guideScenes = [...guide.querySelectorAll('[data-tour-scene]')];
  const guidePages = [...guide.querySelectorAll('[data-guide-page]')];
  const guidePlay = document.getElementById('guidePlay');
  let guideStep = 0;
  let guidePlaying = !reducedMotion.matches;
  let guideVisible = false;
  let guideTimer;
  function guideSchedule() {
    clearTimeout(guideTimer);
    const active = guidePlaying && guideVisible && !document.hidden && !dialog.open;
    guide.classList.toggle('is-paused', !active);
    if (active) guideTimer = setTimeout(() => showGuide((guideStep + 1) % steps.length), 8000);
  }
  function showGuide(index) {
    guideStep = index;
    guideScenes.forEach((scene, sceneIndex) => { scene.hidden = sceneIndex !== index; });
    guidePages.forEach((page, pageIndex) => {
      if (pageIndex === index) page.setAttribute('aria-current', 'step');
      else page.removeAttribute('aria-current');
    });
    document.getElementById('guideTitle').textContent = `${index + 1}. ${steps[index].title}`;
    document.getElementById('guideDescription').textContent = guideDescriptions[index];
    guideSchedule();
  }
  function guidePlayback() {
    guide.classList.toggle('is-static', !guidePlaying);
    guidePlay.textContent = guidePlaying ? 'Ⅱ 일시정지' : '자동 재생';
    guidePlay.setAttribute('aria-pressed', String(guidePlaying));
    guidePlay.hidden = reducedMotion.matches;
    guideSchedule();
  }
  guidePages.forEach((page, index) => page.addEventListener('click', () => {
    guidePlaying = false;
    guidePlayback();
    showGuide(index);
  }));
  guidePlay.addEventListener('click', () => {
    guidePlaying = !guidePlaying;
    guidePlayback();
  });
  new IntersectionObserver(entries => {
    guideVisible = entries[0].isIntersecting;
    guideSchedule();
  }, { threshold:0.15 }).observe(guide);
  document.addEventListener('visibilitychange', guideSchedule);
  dialog.addEventListener('close', guideSchedule);
  new MutationObserver(guideSchedule).observe(dialog, { attributes:true, attributeFilter:['open'] });
  reducedMotion.addEventListener('change', () => {
    if (reducedMotion.matches) guidePlaying = false;
    guidePlayback();
  });
  showGuide(0);
  guidePlayback();
  let seen = false;
  try { seen = localStorage.getItem(seenKey) === '1'; } catch { /* Default to showing the guide. */ }
  if (!seen) open();
})();
