/* ---------- 지면별 앱 화면 이미지 (2026-12) ----------
 * 지면명을 눌러 일자별 표를 펼치면, 표 위에 그 지면이 실제 앱 어디에 있는지 보여주는 화면 캡처를 띄운다.
 * - 이미지는 피그마 서비스별 통합본에서 뽑았고, 광고 영역은 빨간 박스로 표시했다. (images/placements/*.webp)
 * - 지면명에 아래 규칙의 키워드가 들어 있으면 그 이미지를 쓴다. 위에서부터 먼저 맞는 규칙이 이긴다.
 *   (AOS/iOS 이름 차이, AOS+iOS 합산 줄 모두 같은 규칙으로 잡힌다)
 * - 새 지면이 생기면 SHOT_RULES에 한 줄, SHOTS에 이미지 정보를 추가하면 된다.
 */
(function(){
  const SHOTS = {
    exp_intro:          {screen:'고속·시외 인트로(첫 화면)', where:'화면 맨 아래 배너'},
    exp_dispatch:       {screen:'고속·시외 배차조회', where:'배차 목록 중간 배너'},
    exp_dispatch_guest: {screen:'고속·시외 배차조회 (비회원)', where:'배차조회 화면 진입 후 전체화면으로 뜨는 전면배너'},
    exp_ticket_top:     {screen:'고속·시외 이용 상세정보 (탑승 전, QR 있음)', where:'화면 맨 위 배너'},
    exp_ticket_bottom:  {screen:'고속·시외 이용 상세정보 (탑승 전, QR 있음)', where:'화면 맨 아래 배너'},
    exp_usage_top:      {screen:'고속·시외 이용 상세정보 (이용내역 진입, QR 없음·취소 승차권 포함)', where:'화면 맨 위 배너'},
    exp_cancel:         {screen:'고속·시외 예매 취소', where:'승차권 정보와 환불금액 사이 배너'},
    home_strip:         {screen:'홈', where:'서비스 아이콘 아래 띠배너'},
    home_popup:         {screen:'홈', where:'앱 진입 시 하단에서 올라오는 팝업 배너'},
    app_exit:           {screen:'홈 (Android 뒤로가기)', where:'앱 종료 확인 팝업 안 광고'},
    route_search:       {screen:'길찾기 검색', where:'즐겨찾기 버튼 아래 배너'},
    pm_intro:           {screen:'자전거·킥보드 / 공공자전거 메인', where:'화면 맨 아래 배너'},
    pm_riding:          {screen:'자전거·킥보드 / 공공자전거 대여중(주행중)', where:'화면 맨 아래 배너'},
    pm_gopass:          {screen:'GO패스 구매', where:'화면 맨 아래 배너'},
    bike_intro:         {screen:'공공자전거 메인', where:'화면 맨 아래 배너'},
    bike_riding:        {screen:'공공자전거 대여중(주행중)', where:'화면 맨 아래 배너'},
    taxi_call:          {screen:'택시 호출중 / 이동중', where:'화면 맨 아래 띠배너'},
    taxi_wait:          {screen:'택시 배차 성공(승차 대기)', where:'화면 맨 아래 띠배너'},
    my_main:            {screen:'마이', where:'무료 마일리지 카드 아래 배너'},
    my_mileage:         {screen:'GO마일리지 내역', where:'화면 맨 아래 배너'},
    usage_list:         {screen:'이용내역', where:'탭 바로 아래 상단 배너'},
    pay_list:           {screen:'결제내역', where:'탭 바로 아래 상단 배너'},
    lounge_feed:        {screen:'대중교통 라운지 · 뉴스피드', where:'메인 기사 아래 배너'},
    lounge_feed_detail: {screen:'대중교통 라운지 · 뉴스피드 상세', where:'화면 맨 아래 고정 배너'},
    air_search:         {screen:'항공 · 항공권 조회', where:'항공편 목록 중간 배너'},
    rent_list:          {screen:'렌터카 · 차량 목록', where:'차량 목록 중간 배너'},
    allmenu:            {screen:'전체메뉴', where:"상단 '광고는 티머니GO' 배너"},
    benefit:            {screen:'혜택', where:'화면 맨 위 배너'},
  };

  // [지면명에 들어 있는 키워드(정규식), 이미지 키] — 위에서부터 먼저 맞는 것이 이긴다
  const SHOT_RULES = [
    // Mobwith B
    [/비회원\s*배차\s*조회.*전면/,            'exp_dispatch_guest'],
    [/고속시외배차조회/,                       'exp_dispatch'],
    [/고속·시외 예매완료 상단/,                'exp_ticket_top'],
    [/고속·시외 예매 하단/,                    'exp_intro'],
    [/홈띠배너/,                               'home_strip'],
    [/홈팝업배너/,                             'home_popup'],
    [/앱 종료 팝업/,                           'app_exit'],
    [/택시 호출\/이동 하단/,                   'taxi_call'],
    [/공공자전거 대여중 하단/,                 'pm_riding'],
    [/공공자전거 인트로 하단/,                 'pm_intro'],
    // 애드팝콘 SSP
    [/고속시외_비회원_배차조회_전면배너/,      'exp_dispatch_guest'],
    [/고속시외_배차조회_중단/,                 'exp_dispatch'],
    [/고속시외_인트로_하단/,                   'exp_intro'],
    [/고속시외_승차권_하단/,                   'exp_ticket_bottom'],
    [/고속시외_이용상세정보_상단/,             'exp_usage_top'],
    [/고속시외_예매취소_가운데/,               'exp_cancel'],
    [/공항버스_인트로/,                        'exp_intro'],
    [/공항버스_배차조회/,                      'exp_dispatch'],
    [/공항버스_승차권_하단/,                   'exp_ticket_bottom'],
    [/택시배차성공_하단/,                      'taxi_wait'],
    [/마이페이지_NAM/,                         'my_main'],
    [/마일리지_상세/,                          'my_mileage'],
    [/공통_이용내역_상단/,                     'usage_list'],
    [/공통_결제내역_상단/,                     'pay_list'],
    [/대중교통라운지_피드상세/,                'lounge_feed_detail'],
    [/대중교통라운지_피드_/,                   'lounge_feed'],
    [/공통_홈화면_하단/,                       'home_strip'],
    [/혜택_NAM/,                               'benefit'],
    [/공공자전거_주행중/,                      'bike_riding'],
    [/공공자전거_인트로/,                      'bike_intro'],
    [/PM_주행중/,                              'pm_riding'],
    [/PM_인트로/,                              'pm_intro'],
    [/PM_GO패스/,                              'pm_gopass'],
    [/공통_전체메뉴/,                          'allmenu'],
    [/공통_길찾기 검색/,                       'route_search'],
    [/항공_배차조회/,                          'air_search'],
    [/렌터카_차량목록/,                        'rent_list'],
  ];

  function shotKeyFor(name){
    const n = String(name == null ? '' : name);
    for (const [re, key] of SHOT_RULES) if (re.test(n)) return key;
    return null;
  }
  const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  // 일자별 표 위에 넣을 HTML. 맞는 이미지가 없으면 빈 문자열(아무것도 안 보임)
  window.placementShotHtml = function(name){
    const key = shotKeyFor(name);
    if (!key || !SHOTS[key]) return '';
    const s = SHOTS[key], src = `./images/placements/${key}.webp`;
    return `<div class="pshot">
      <img class="pshot-img" src="${src}" alt="${esc(s.screen)} 화면" loading="lazy" data-pshot="${src}" title="클릭하면 크게 보기">
      <div class="pshot-meta">
        <div class="pshot-label">실제 앱 화면</div>
        <div class="pshot-screen">${esc(s.screen)}</div>
        <div class="pshot-where"><span class="pshot-dot"></span>${esc(s.where)}</div>
        <div class="pshot-hint">빨간 박스가 이 지면의 광고 위치예요. 이미지를 누르면 크게 볼 수 있어요.</div>
      </div>
    </div>`;
  };

  const css = `
  .pshot{display:flex;gap:18px;align-items:flex-start;margin:4px 0 16px;text-align:left;font-family:var(--sans,system-ui,sans-serif);}
  .pshot-img{height:300px;width:auto;border-radius:12px;border:1px solid var(--border,#333);cursor:zoom-in;background:#fff;flex:none;}
  .pshot-meta{display:flex;flex-direction:column;gap:6px;padding-top:4px;min-width:0;}
  .pshot-label{font-size:11.5px;font-weight:700;letter-spacing:.02em;color:var(--text-dim,#999);}
  .pshot-screen{font-size:15px;font-weight:700;color:var(--text,#eee);}
  .pshot-where{font-size:13.5px;color:var(--text,#eee);display:flex;align-items:center;gap:7px;}
  .pshot-dot{width:10px;height:10px;border-radius:3px;background:#ff2d55;flex:none;}
  .pshot-hint{font-size:12px;color:var(--text-dim,#999);margin-top:4px;}
  .pshot-lb{position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.75);display:flex;align-items:center;justify-content:center;cursor:zoom-out;}
  .pshot-lb img{max-height:92vh;max-width:92vw;border-radius:14px;background:#fff;}
  @media (max-width:640px){ .pshot{flex-direction:column;} .pshot-img{height:240px;} }`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  // 이미지 클릭 → 크게 보기 (표가 다시 그려져도 동작하도록 문서 전체에서 위임 처리)
  document.addEventListener('click', e => {
    const img = e.target.closest && e.target.closest('[data-pshot]');
    if (img){
      e.stopPropagation();
      const lb = document.createElement('div'); lb.className = 'pshot-lb';
      lb.innerHTML = `<img src="${img.getAttribute('data-pshot')}" alt="">`;
      lb.addEventListener('click', () => lb.remove());
      document.body.appendChild(lb);
      return;
    }
  }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.pshot-lb').forEach(n => n.remove()); });
})();
