#!/usr/bin/env python3
"""
오퍼월 광고 매출 대시보드 — 데이터 갱신 스크립트 (GitHub Actions에서 실행)

세 개의 JSON을 만듭니다:
- data.json      : 벤더 통합 일별 매출 (NBT_Adison, Buzzvil, APCORN_SSP, ADOP 점신·Bidmad·Blomics·아바티, Mobwith_A, ...)
- mobwith-a.json  : Mobwith A 일별 상세 지표(노출수/클릭수/CTR/CPC/정산금액/eCPM)
- mobwith-b.json  : Mobwith B 지면별 스냅샷(노출수/클릭수/CTR/CPC/정산금액/eCPM)
- apcorn-ssp.json : APCORN SSP 지면별 일별 지표
- adop.json       : ADOP(테크랩스) 지면별 일별 지표 — 점신(ADOP_raw) + Bidmad(ADOP_Bidmad_raw) + Blomics(ADOP_Blomics_raw) + 아바티(ADOP_Avatye_raw)

구글시트를 gviz 엔드포인트로 읽어옵니다. 읽는 방식은 두 가지이며 자동으로 고릅니다.

1) 서비스 계정 인증 (권장) — 환경변수 GOOGLE_SERVICE_ACCOUNT_JSON 에 서비스 계정
   키(JSON 전체)가 들어 있으면, 그 계정으로 로그인한 상태로 시트를 읽습니다.
   이때 시트는 '링크 공개'를 끄고 서비스 계정 이메일에만 '뷰어'로 공유하면 됩니다.
   (GitHub Actions에서는 저장소 Secrets에 같은 이름으로 넣고 워크플로에서 넘겨줍니다.)
2) 공개 링크 (예전 방식) — 위 환경변수가 없으면 인증 없이 읽습니다. 이 경우 시트가
   "링크가 있는 모든 사용자: 뷰어"로 공유되어 있어야 합니다.

ADPOPCORN_SSP 탭은 APCORN_SSP와 값이 중복되는 레거시 탭으로 판단되어 제외했습니다.
APCORN_SSP(media_cost)·ADOP(mediaRevNo)는 원본이 USD라, Frankfurter(ECB 기준) 당일
환율로 원화 환산합니다. 환율 조회가 실패하면 자동으로 USD 원본 표시로 폴백합니다.
"""
import json
import time
import os
import re
import urllib.request
import urllib.parse
import urllib.error
from datetime import date, datetime, timedelta

SPREADSHEET_ID = '1k4HyjTk6SOAcL9KGcs1tka8s_t_7x9Knm8C5xBzu0Fc'

FX_BASE = 'USD'
FX_QUOTE = 'KRW'

VENDOR_CONFIG = {
    'NBT_Adison': {'label': 'NBT 애디슨', 'date_col': '날짜', 'group': 'Offerwall',
                   'formula': {'type': 'subtract', 'cols': ['매출', '지급 리워드']},
                   'unit': '매출 - 지급 리워드 (원)', 'currency': 'KRW'},
    'Buzzvil':    {'label': 'Buzzvil', 'date_col': 'date', 'group': 'Offerwall',
                   'formula': {'type': 'subtract', 'cols': ['revenue', 'cost']},
                   'unit': 'revenue - cost', 'currency': 'KRW'},
    'APCORN_SSP': {'label': 'APCORN SSP', 'date_col': 'date', 'group': 'AdNetwork',
                   'formula': {'type': 'multiply', 'col': 'media_cost', 'factor': 0.8},
                   'unit': 'media_cost × 80%', 'unit_krw': 'media_cost × 80% (원화 환산)', 'currency': 'USD'},
    # ADOP는 계정이 둘이다(2026-09~): 기존 계정 = 점신, 새 계정 = Bidmad. 키(=시트 이름)는 그대로 두고 표시명만 구분.
    # mediaRevNo는 테크랩스 수수료를 떼기 전 금액(USD). 계약상 매체 몫만 매출로 잡는다 (2026-11 확인).
    #   점신 7:3 → 70%,  Bidmad·Blomics·아바티 9:1 → 90%.  요율이 바뀌면 여기 factor와 아래 ADOP_ACCOUNTS의 share를 같이 고칠 것.
    'ADOP':       {'label': 'ADOP(테크랩스 점신)', 'date_col': 'date', 'group': 'Rewarded',
                   'formula': {'type': 'multiply', 'col': 'mediaRevNo', 'factor': 0.7},
                   'unit': 'mediaRevNo × 70%', 'unit_krw': 'mediaRevNo × 70% (원화 환산)', 'currency': 'USD'},
    'ADOP_Bidmad': {'label': 'ADOP(테크랩스 Bidmad)', 'date_col': 'date', 'group': 'Rewarded',
                   'formula': {'type': 'multiply', 'col': 'mediaRevNo', 'factor': 0.9},
                   'unit': 'mediaRevNo × 90%', 'unit_krw': 'mediaRevNo × 90% (원화 환산)', 'currency': 'USD'},
    # 세 번째 계정(2026-10~). optional: 시트 탭이 아직 없거나 비어 있으면 대시보드에서 조용히 빠진다
    # (연동 초기에 탭이 생기기 전 갱신이 돌아도 전체가 실패하지 않도록).
    'ADOP_Blomics': {'label': 'ADOP(테크랩스 Blomics)', 'date_col': 'date', 'group': 'Rewarded',
                   'formula': {'type': 'multiply', 'col': 'mediaRevNo', 'factor': 0.9},
                   'unit': 'mediaRevNo × 90%', 'unit_krw': 'mediaRevNo × 90% (원화 환산)', 'currency': 'USD', 'optional': True},
    # 네 번째 계정 아바티(Avatye, 2026-10~). Blomics와 같은 optional 처리.
    'ADOP_Avatye': {'label': 'ADOP(테크랩스 아바티)', 'date_col': 'date', 'group': 'Rewarded',
                   'formula': {'type': 'multiply', 'col': 'mediaRevNo', 'factor': 0.9},
                   'unit': 'mediaRevNo × 90%', 'unit_krw': 'mediaRevNo × 90% (원화 환산)', 'currency': 'USD', 'optional': True},
    'Mobwith A':  {'label': 'Mobwith (SSP)', 'date_col': '날 짜', 'value_col': '정산금액', 'group': 'AdNetwork',
                   'unit': '정산금액 (원)', 'currency': 'KRW'},
    'ADPOPCORN_Offerwall': {'label': 'ADPOPCORN 오퍼월', 'date_col': 'date', 'group': 'Offerwall',
                   'formula': {'type': 'multiply', 'col': 'total_revenue', 'factor': 0.6},
                   'unit': 'total_revenue × 60%', 'currency': 'KRW'},
}

# Mobwith A/C 상세 지표(일별). 2026-09 개편: A는 SSP만, C는 직광고만 담는다.
# (원래 A에 합쳐져 있던 직광고 수치를 C로 분리) 두 시트는 컬럼 구조가 동일하다.
MOBWITH_A_SHEET = 'Mobwith A'
MOBWITH_C_SHEET = 'Mobwith C'
MOBWITH_A_COLS = {'date': '날 짜', 'impressions': '노출수', 'clicks': '클릭수', 'revenue': '정산금액'}

# Mobwith B — 날짜×지면 구조. 2026-09 개편으로 '광고유형'(SSP/직광고) 컬럼이 추가됨.
MOBWITH_B_SHEET = 'Mobwith B'
MOBWITH_B_COLS = {
    'date': '일자(Date)', 'id': 's값(Placement ID)', 'name': '지면명 (Placement Name)',
    'os': 'OS (Platform)', 'adtype': '광고유형',
    'impressions': '노출수', 'clicks': '클릭수', 'revenue': '정산금액',
}
# 대조 허용 오차(원). 수기 이관·반올림에서 오는 1원 미만 차이는 경고하지 않는다.
RECONCILE_TOLERANCE = 5.0

# gviz 응답은 "google.visualization.Query.setResponse({...});" 형태의 JSONP 래퍼로 옴
GVIZ_RESPONSE_RE = re.compile(r'^[^(]*\((.*)\);?\s*$', re.DOTALL)


def http_get(url, timeout=30, headers=None):
    h = {'User-Agent': 'Mozilla/5.0'}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8')


_SHEET_CACHE = {}
_TOKEN = {'value': None, 'tried': False}
SERVICE_ACCOUNT_ENV = 'GOOGLE_SERVICE_ACCOUNT_JSON'


def google_access_token():
    """서비스 계정 키가 환경변수에 있으면 구글 접근 토큰을 받아 돌려준다(없으면 None).

    한 번 실행에 1시간 넘게 걸리지 않으므로 토큰은 처음 한 번만 받는다.
    google-auth 패키지가 필요하다 (워크플로에서 pip install google-auth requests)."""
    if _TOKEN['tried']:
        return _TOKEN['value']
    _TOKEN['tried'] = True
    raw = os.environ.get(SERVICE_ACCOUNT_ENV, '').strip()
    if not raw:
        return None
    try:
        info = json.loads(raw)
    except ValueError:
        raise RuntimeError('%s 값이 올바른 JSON이 아닙니다. 서비스 계정 키 파일 내용을 '
                           '그대로(중괄호 포함 전체) 넣었는지 확인하세요.' % SERVICE_ACCOUNT_ENV)
    from google.oauth2 import service_account
    import google.auth.transport.requests
    creds = service_account.Credentials.from_service_account_info(info, scopes=[
        'https://www.googleapis.com/auth/spreadsheets.readonly',
        'https://www.googleapis.com/auth/drive.readonly',
    ])
    creds.refresh(google.auth.transport.requests.Request())
    _TOKEN['value'] = creds.token
    print('  · 구글 시트: 서비스 계정(%s)으로 읽습니다' % info.get('client_email', '?'))
    return _TOKEN['value']


def fetch_sheet_rows(sheet_name):
    """공개 gviz JSON 엔드포인트에서 시트 하나의 (컬럼 라벨, 행 데이터)를 가져옴.

    한 번 실행하는 동안 같은 시트를 두 번 이상 읽는 경우가 있어(예: Mobwith A는
    통합 매출용과 상세 페이지용으로 각각 필요) 결과를 캐시해 네트워크 요청을 줄인다.
    스크립트는 매 실행마다 새 프로세스로 뜨므로 캐시가 오래 남을 걱정은 없다."""
    if sheet_name in _SHEET_CACHE:
        return _SHEET_CACHE[sheet_name]
    url = ('https://docs.google.com/spreadsheets/d/{}/gviz/tq?'
           'tqx=out:json&headers=1&sheet={}').format(
        SPREADSHEET_ID, urllib.parse.quote(sheet_name))
    token = google_access_token()
    raw = http_get(url, headers={'Authorization': 'Bearer ' + token} if token else None)
    m = GVIZ_RESPONSE_RE.match(raw)
    if not m:
        if '<html' in raw[:500].lower():
            # 비공개 시트를 권한 없이 읽으면 JSON 대신 로그인 화면(HTML)이 온다
            raise RuntimeError(
                '시트 "%s"를 읽을 권한이 없습니다. %s'
                % (sheet_name,
                   '서비스 계정 이메일이 시트에 뷰어로 공유되어 있는지 확인하세요.' if token else
                   '시트 링크 공개를 껐다면 GitHub Secrets에 %s를 등록하고 워크플로에서 넘겨주세요.'
                   % SERVICE_ACCOUNT_ENV))
        raise RuntimeError('시트 "%s"에서 예상치 못한 gviz 응답 형식' % sheet_name)
    payload = json.loads(m.group(1))
    table = payload.get('table', {})
    cols = [c.get('label') or '' for c in table.get('cols', [])]
    rows = []
    for r in table.get('rows', []):
        cells = r.get('c') or []
        # 한 컬럼에 형식이 섞여 있으면(예: 날짜 칸 일부는 날짜, 일부는 20260905 같은 숫자)
        # gviz가 소수 형식 쪽의 v를 null로 비워 보낼 때가 있다. 그때는 화면 표시값(f)이라도 쓴다.
        row = [((cell.get('v') if cell.get('v') is not None else cell.get('f')) if cell else None)
               for cell in cells]
        while len(row) < len(cols):
            row.append(None)
        rows.append(row)
    _SHEET_CACHE[sheet_name] = (cols, rows)
    return cols, rows


def parse_gviz_value(v):
    """gviz의 'v' 필드를 파이썬 값으로. 날짜는 'Date(Y,M,D)' 문자열(월은 0-index)."""
    if v is None:
        return None
    if isinstance(v, str) and v.startswith('Date('):
        nums = [int(x) for x in re.findall(r'-?\d+', v)]
        y, mo, d = nums[0], nums[1] + 1, nums[2]
        return date(y, mo, d)
    return v


def _strip_leading_quote(v):
    """시트에 숫자를 '텍스트로 강제'하려고 홑따옴표(')를 붙이다가, 그 따옴표가
    수식 기호가 아니라 실제 문자로 셀에 남아버리는 실수를 방어한다
    (예: Placement ID가 10896122가 아니라 '10896122 로 들어옴).

    이걸 안 걸러내면:
      - Mobwith B: id를 int()로 바꾸다 실패해서 그 행 전체가 조용히 빠지고,
        해당 날짜에 유효한 행이 하나도 없으면 날짜 자체가 통째로 사라진다
        (그 결과 지면별 히트맵의 '최근'이 실제보다 며칠 뒤처진 것처럼 보인다).
      - APCORN / 생애주기 시트: id가 매핑 시트의 키와 한 글자 어긋나서
        엉뚱하게 '미등록' 지면으로 갈라지거나 기록을 못 찾는다.
    (2026-09-22부터 Mobwith B 시트에서 실제로 발견됨)"""
    if isinstance(v, str):
        v = v.strip()
        while v.startswith("'"):
            v = v[1:]
        v = v.strip()
    return v


def normalize_date(v):
    v = parse_gviz_value(v)
    if isinstance(v, date):
        return v.strftime('%Y-%m-%d')
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        s = str(int(round(v)))
        if len(s) != 8:
            return None
        return '%s-%s-%s' % (s[0:4], s[4:6], s[6:8])
    if isinstance(v, str) and v.strip():
        t = v.strip().replace('.', '-').replace('/', '-')
        if re.fullmatch(r'\d{8}', t):  # '20260926' 형태 (ADOP sdate 등)
            return '%s-%s-%s' % (t[0:4], t[4:6], t[6:8])
        parts = t.split('-')
        if len(parts) != 3:
            return None
        if len(parts[0]) == 4:
            y, mo, d = parts
        elif len(parts[2]) == 4:
            mo, d, y = parts
        else:
            return None
        try:
            return '%04d-%02d-%02d' % (int(y), int(mo), int(d))
        except ValueError:
            return None
    return None


def read_vendor_series(sheet_name, date_col, value_col):
    cols, rows = fetch_sheet_rows(sheet_name)
    if date_col not in cols or value_col not in cols:
        return {}
    di, vi = cols.index(date_col), cols.index(value_col)
    by_date = {}
    for row in rows:
        if di >= len(row) or vi >= len(row):
            continue
        d = normalize_date(row[di])
        if not d:
            continue
        v = parse_gviz_value(row[vi])
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        by_date[d] = float(v)  # 중복 날짜는 마지막 값으로 덮어씀 (실측상 값 동일)
    return by_date


def read_sheet_rows_by_cols(sheet_name, cols_map):
    """cols_map: {key: 헤더라벨}. 시트에서 해당 컬럼들만 뽑아 {key: 원시값, ...} 딕셔너리
    리스트로 반환한다 (parse_gviz_value 적용 전 원시값). 필요한 헤더가 하나라도 없으면
    빈 리스트를 반환해 상위 로직이 안전하게 폴백하도록 한다. 모든 값이 비어있는 행
    (시트 끝의 빈 줄 등)은 건너뛴다."""
    cols, rows = fetch_sheet_rows(sheet_name)
    idx = {}
    for key, label in cols_map.items():
        if label not in cols:
            return []
        idx[key] = cols.index(label)
    out = []
    for row in rows:
        if all((row[i] is None) for i in idx.values() if i < len(row)):
            continue
        out.append({key: (row[i] if i < len(row) else None) for key, i in idx.items()})
    return out


def _norm_header(s):
    """헤더 비교용 정규화. 공백/대소문자/괄호 꼬리표 차이를 무시한다.
    'Placement iD', 'Placement ID (S)', 's값(Placement ID)' 같은 표기 흔들림과
    '시작 시점' / '시작시점' 같은 띄어쓰기 차이 때문에 시트 전체를 못 읽는 일을 막는다."""
    if not isinstance(s, str):
        return ''
    s = s.strip().lower()
    s = re.sub(r'\s+', '', s)
    s = re.sub(r'\([^)]*\)$', '', s)   # 끝에 붙은 (S), (Platform) 등 제거
    return s


def read_sheet_rows_flex(sheet_name, spec, required=(), fetch_fn=None):
    """헤더 이름이 조금 달라도 읽어내는 버전.

    spec: {key: [가능한 헤더 후보들]}
    required: 이 key들이 하나라도 없으면 [] 반환 (상위에서 폴백)
    없는 선택 컬럼은 값 None으로 채워 넣는다 — 컬럼 하나 빠졌다고 시트 전체를
    버리지 않기 위해서.
    """
    fetch_fn = fetch_fn or fetch_sheet_rows
    cols, rows = fetch_fn(sheet_name)
    norm_cols = [_norm_header(c) for c in cols]

    idx = {}
    for key, candidates in spec.items():
        found = None
        for cand in candidates:
            n = _norm_header(cand)
            if n in norm_cols:
                found = norm_cols.index(n)
                break
        if found is not None:
            idx[key] = found

    missing_required = [k for k in required if k not in idx]
    if missing_required:
        print('  ! %s: 필수 컬럼을 못 찾음 %s (시트 헤더: %s)'
              % (sheet_name, missing_required, cols))
        return []

    out = []
    for row in rows:
        vals = [row[i] for i in idx.values() if i < len(row)]
        if vals and all(v is None for v in vals):
            continue
        out.append({k: (row[i] if i < len(row) else None) for k, i in idx.items()})
    return out


def _num_or_none(v):
    v = parse_gviz_value(v)
    if isinstance(v, str):
        # 시트에 '2,263,366' / '0.30%' / '₩914,257' 처럼 텍스트로 들어간 숫자도 읽는다
        t = v.strip().lstrip("'").replace(',', '').replace('₩', '').replace(' ', '')
        pct = t.endswith('%')
        if pct:
            t = t[:-1]
        if re.fullmatch(r'-?\d+(?:\.\d+)?', t):
            return float(t) / 100 if pct else float(t)
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def read_vendor_series_for_vendor(key, cfg):
    """VENDOR_CONFIG 항목 하나를 읽어 {날짜: 값} 딕셔너리로 반환한다.

    cfg에 'formula'가 있으면(뺄셈/곱셈) 필요한 컬럼을 전부 읽어 계산하고, 계산에
    필요한 값 중 하나라도 비어 있으면 그 날짜는 아예 결과에서 뺀다(예: '지급 리워드'가
    비어있는데 0으로 치면 매출이 실제보다 부풀려 보이므로) — 대시보드에는 그 날이
    다른 날들과 마찬가지로 '데이터 없음(공백)'으로 나타난다.
    formula가 없으면 기존처럼 단일 컬럼(value_col)을 그대로 읽는다."""
    date_col = cfg['date_col']
    if 'formula' not in cfg:
        return read_vendor_series(key, date_col, cfg['value_col'])

    formula = cfg['formula']
    needed_cols = list(formula['cols']) if formula['type'] == 'subtract' else [formula['col']]
    cols_map = {'__date__': date_col}
    for c in needed_cols:
        cols_map[c] = c
    rows = read_sheet_rows_by_cols(key, cols_map)

    by_date = {}
    bad_dates = []
    for r in rows:
        d = normalize_date(r.get('__date__'))
        if not d:
            # 값은 있는데 날짜를 못 읽은 행 — 날짜 입력 양식이 바뀌었을 때 조용히 빠지지 않게 로그로 남긴다
            if any(_num_or_none(r.get(c)) is not None for c in needed_cols):
                bad_dates.append(r.get('__date__'))
            continue
        vals = [_num_or_none(r.get(c)) for c in needed_cols]
        if any(v is None for v in vals):
            continue
        if formula['type'] == 'subtract':
            by_date[d] = vals[0] - vals[1]
        else:  # multiply
            by_date[d] = vals[0] * formula['factor']
    if bad_dates:
        print('  ! %s: 날짜를 읽지 못해 빠진 행 %d개 (예: %s) — 날짜 칸 입력 양식을 확인하세요'
              % (key, len(bad_dates), bad_dates[:3]))
    return by_date


def _read_daily_sheet(sheet_name, fetch_fn):
    """A/C처럼 '날짜별 1행' 구조인 시트를 {날짜: (노출,클릭,정산)}으로 읽는다."""
    by_date = {}
    for r in fetch_fn(sheet_name, MOBWITH_A_COLS):
        d = normalize_date(r.get('date'))
        imp = _num_or_none(r.get('impressions'))
        clk = _num_or_none(r.get('clicks'))
        rev = _num_or_none(r.get('revenue'))
        if not d or imp is None or clk is None or rev is None:
            continue
        by_date[d] = (imp, clk, rev)  # 중복 날짜는 마지막 값으로 덮어씀
    return by_date


def _series_from(by_date, dates):
    """날짜축에 맞춰 시계열로 펼치고 비율 지표를 파생한다.
    비율은 항상 노출·클릭·정산의 합에서 계산해, 프론트에서 기간 가중평균을 낼 때도
    '일별 비율의 단순평균'이 되지 않도록 한다."""
    imp = [by_date[d][0] if d in by_date else None for d in dates]
    clk = [by_date[d][1] if d in by_date else None for d in dates]
    rev = [by_date[d][2] if d in by_date else None for d in dates]
    return {
        'impressions': imp, 'clicks': clk, 'revenue': rev,
        'ctr':  [(c / i) if i else None for i, c in zip(imp, clk)],
        'cpc':  [(r / c) if c else None for c, r in zip(clk, rev)],
        'ecpm': [(r / i * 1000) if i else None for i, r in zip(imp, rev)],
        'gaps': find_gaps(rev),
    }


def build_mobwith_daily_payload(fetch_fn=None):
    """Mobwith 일별 지표를 SSP(A) / 직광고(C) / 전체(A+C) 세 벌로 만든다.

    통합 매출 대시보드에는 SSP만 반영되지만(직광고는 애드네트워크 매출이 아니므로),
    Mobwith 상세 화면에서는 셋 다 보여주기 위해 한 파일에 담는다.
    전체는 두 시트를 날짜별로 더해서 만들며, 한쪽만 값이 있는 날은 그 값만 쓴다
    (양쪽 다 없는 날만 공백)."""
    fetch_fn = fetch_fn or read_sheet_rows_by_cols
    ssp_by_date = _read_daily_sheet(MOBWITH_A_SHEET, fetch_fn)
    dir_by_date = _read_daily_sheet(MOBWITH_C_SHEET, fetch_fn)

    all_keys = sorted(set(ssp_by_date) | set(dir_by_date))
    if not all_keys:
        empty = {'impressions': [], 'clicks': [], 'revenue': [],
                 'ctr': [], 'cpc': [], 'ecpm': [], 'gaps': []}
        return {'dates': [], 'series': {'ssp': dict(empty), 'direct': dict(empty), 'all': dict(empty)},
                'generatedAt': now_str()}

    dates = build_date_range(all_keys[0], all_keys[-1])

    combined = {}
    for d in dates:
        a, c = ssp_by_date.get(d), dir_by_date.get(d)
        if a is None and c is None:
            continue
        a = a or (0.0, 0.0, 0.0)
        c = c or (0.0, 0.0, 0.0)
        combined[d] = (a[0] + c[0], a[1] + c[1], a[2] + c[2])

    return {
        'dates': dates,
        'series': {
            'ssp': _series_from(ssp_by_date, dates),
            'direct': _series_from(dir_by_date, dates),
            'all': _series_from(combined, dates),
        },
        'generatedAt': now_str(),
    }


def clean_placement_name(n):
    """'\xa0상세보기' 접미사(모비위드 리포트의 상세 링크 라벨) 제거."""
    n = n.replace('\xa0', ' ').strip()
    n = re.sub(r'\s*상세보기\s*$', '', n)
    return n.strip()


def build_mobwith_b_payload(fetch_fn=None):
    """Mobwith B — 일자 x 지면 x 광고유형(SSP/직광고) 매트릭스.

    [빠진 row를 0으로 채우는 규칙]
    시트에는 "값이 전부 0인 날은 row를 아예 안 만든" 구간이 있다(8월). 이걸 그냥
    결측으로 두면 실제로는 0원인 날이 '데이터 없음'이 되어 그래프가 끊기고 변화율
    계산에서도 빠진다. 그렇다고 무조건 0으로 채우면 이번엔 '중지된 지면'이 영원히
    0원 행으로 남는다. 그래서 지면마다 활동 구간(첫 row 날짜 ~ 마지막 row 날짜)을
    잡고, 그 안에서만 빠진 (날짜 x 광고유형)을 0으로 채운다. 구간 밖(시작 전/중지 후)은
    공백으로 남긴다. 단 그 날짜가 시트에 통째로 없으면(수집 실패) 구간 안이어도
    공백을 유지한다 — 수집 실패를 0원으로 둔갑시키지 않기 위해.

    광고유형 값은 하드코딩하지 않고 시트에 등장한 값을 그대로 쓴다(나중에 유형이
    늘어나면 시트만 고쳐도 화면에 반영되도록).
    """
    fetch_fn = fetch_fn or read_sheet_rows_by_cols
    rows = fetch_fn(MOBWITH_B_SHEET, MOBWITH_B_COLS)

    dates_in_sheet = set()
    ad_types = []
    by_id = {}
    for r in rows:
        d = normalize_date(r.get('date'))
        pid_raw = _strip_leading_quote(parse_gviz_value(r.get('id')))
        imp = _num_or_none(r.get('impressions'))
        clk = _num_or_none(r.get('clicks'))
        rev = _num_or_none(r.get('revenue'))
        if not d or pid_raw is None or imp is None or clk is None or rev is None:
            continue
        try:
            pid = int(pid_raw)
        except (TypeError, ValueError):
            continue
        at_raw = r.get('adtype')
        at = at_raw.strip() if isinstance(at_raw, str) and at_raw.strip() else '미분류'
        if at not in ad_types:
            ad_types.append(at)

        name_raw = r.get('name')
        name = clean_placement_name(name_raw) if isinstance(name_raw, str) else str(pid)
        os_raw = r.get('os')
        os_val = os_raw if isinstance(os_raw, str) and os_raw.strip() else None

        dates_in_sheet.add(d)
        e = by_id.setdefault(pid, {'id': pid, 'name': name, 'os': os_val, 'cells': {}})
        e['cells'][(d, at)] = (imp, clk, rev)  # 중복은 마지막 값으로 덮어씀
        e['name'] = name
        if os_val:
            e['os'] = os_val

    if not dates_in_sheet:
        return {'dates': [], 'adTypes': [], 'placements': [], 'generatedAt': now_str()}

    dates = build_date_range(min(dates_in_sheet), max(dates_in_sheet))
    latest = dates[-1]

    placements = []
    for pid, e in by_id.items():
        own_dates = sorted({d for (d, _at) in e['cells']})
        first_d, last_d = own_dates[0], own_dates[-1]

        by_type = {}
        for at in ad_types:
            imps, clks, revs = [], [], []
            for d in dates:
                cell = e['cells'].get((d, at))
                if cell is not None:
                    imps.append(cell[0]); clks.append(cell[1]); revs.append(cell[2])
                elif d in dates_in_sheet and first_d <= d <= last_d:
                    imps.append(0.0); clks.append(0.0); revs.append(0.0)  # 안 적은 0
                else:
                    imps.append(None); clks.append(None); revs.append(None)
            by_type[at] = {'impressions': imps, 'clicks': clks, 'revenue': revs}

        placements.append({
            'id': pid, 'name': e['name'], 'os': e['os'],
            'byType': by_type,
            'lastDate': last_d,
            # 최신 날짜에 row가 없으면 중지(또는 일시정지)된 것으로 본다
            'stopped': last_d < latest,
        })

    def total_rev(p):
        s = 0.0
        for at in ad_types:
            s += sum(v for v in p['byType'][at]['revenue'] if v is not None)
        return s
    placements.sort(key=lambda p: -total_rev(p))

    return {'dates': dates, 'adTypes': ad_types, 'placements': placements,
            'generatedAt': now_str()}


def reconcile_mobwith(daily, b_payload):
    """B를 광고유형별로 날짜 합산한 값이 A(SSP)/C(직광고)와 맞는지 대조한다.

    수기로 수치를 옮긴 구조라 어긋날 수 있는데, 이런 불일치는 나중에 발견하면
    원인을 찾기가 매우 어렵다. 그래서 갱신할 때마다 자동으로 확인하고 차이나는
    날짜를 payload에 남겨 화면에 경고로 띄운다. 반올림 수준(RECONCILE_TOLERANCE)
    차이는 무시한다.
    """
    date_idx = {d: i for i, d in enumerate(daily['dates'])}
    # 화면 토글 키(ssp/direct)와 시트의 광고유형 값을 잇는다
    pairs = [('ssp', 'SSP'), ('direct', '직광고')]

    issues = []
    for series_key, at in pairs:
        if at not in b_payload.get('adTypes', []):
            continue
        sheet_rev = daily['series'][series_key]['revenue']
        for i, d in enumerate(b_payload['dates']):
            if d not in date_idx:
                continue
            b_sum = 0.0
            any_val = False
            for p in b_payload['placements']:
                v = p['byType'][at]['revenue'][i]
                if v is not None:
                    b_sum += v; any_val = True
            expected = sheet_rev[date_idx[d]]
            if not any_val or expected is None:
                continue
            diff = b_sum - expected
            if abs(diff) > RECONCILE_TOLERANCE:
                issues.append({'date': d, 'type': at,
                               'sheet': round(expected, 2), 'heatmap': round(b_sum, 2),
                               'diff': round(diff, 2)})
    issues.sort(key=lambda x: (x['date'], x['type']))
    return issues


def build_date_range(start_s, end_s):
    start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
    out, d = [], start
    while d <= end:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def find_gaps(arr):
    gaps, i, n = [], 0, len(arr)
    while i < n:
        if arr[i] is None:
            j = i
            while j < n and arr[j] is None:
                j += 1
            gaps.append([i, j - 1])
            i = j
        else:
            i += 1
    return gaps


# ---------------------------------------------------------------------------
# 환율 (USD→KRW, ECB 기준 · Frankfurter)
#  - 한 번 받은 환율은 data.json의 fxRates에 저장해 두고(FX_CACHE_FILE), 다음 실행 때 다시 쓴다.
#  - API는 1년 단위로 나눠 요청하고, 실패하면 3번까지 다시 시도한다.
#  - 그래도 실패하면 저장된 환율로 계산한다(저장본 이후 날짜는 마지막 환율을 이어 씀).
#    → 환율 사이트가 잠깐 멈춰도 USD 매체가 대시보드에서 빠지지 않는다.
#  - 한 번의 실행에서 세 번(data/apcorn/adop) 부르므로 결과를 메모리에 모아 재사용한다.
# ---------------------------------------------------------------------------
FX_CACHE_FILE = 'data.json'          # 이전 실행이 남긴 fxRates를 여기서 읽는다
_FX_KNOWN = {}                       # 날짜 → 환율 (이번 실행에서 받은 것 + 저장본)
_FX_FETCHED = set()                  # 이번 실행에서 API로 받아 본 (연도 구간) 키
FX_STATUS = {'used': {}, 'down': set(), 'dailyFails': {}}   # 이번 실행에서 쓴 출처(날짜 수) / 실패한 출처


def _load_fx_cache():
    if _FX_KNOWN.get('__loaded__'):
        return
    _FX_KNOWN['__loaded__'] = True
    try:
        with open(FX_CACHE_FILE, encoding='utf-8') as f:
            saved = (json.load(f) or {}).get('fxRates') or {}
        for d, v in saved.items():
            if isinstance(v, (int, float)) and v > 0:
                _FX_KNOWN.setdefault(d, v)
    except Exception:
        pass


# --- 환율 출처 목록 (위에서부터 시도, 기준 환율은 따로 정하지 않음: 되는 곳 값을 쓴다) ---
# 기간 출처: 한 번 요청으로 여러 날짜를 받는 곳. 1년 단위로 요청.
# 일별 출처: 날짜마다 1번씩 불러야 하는 곳. 기간 출처로 못 채운 날짜만, 최근 날짜부터 FX_DAILY_MAX_DAYS까지.
# 어떤 출처가 이번 실행에서 한 번 완전히 실패하면, 그 실행 동안은 다시 부르지 않는다(실행 시간 폭증 방지).

def _fx_frankfurter(a, b):
    url = 'https://api.frankfurter.dev/v1/%s..%s?base=%s&symbols=%s' % (a, b, FX_BASE, FX_QUOTE)
    data = json.loads(http_get(url, timeout=30))
    out = {}
    for d, obj in (data.get('rates') or {}).items():
        if isinstance(obj, dict) and isinstance(obj.get(FX_QUOTE), (int, float)):
            out[d] = obj[FX_QUOTE]
    return out


def _fx_yahoo(a, b):
    from datetime import timezone
    t0 = int(datetime.strptime(a, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp())
    t1 = int(datetime.strptime(b, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp()) + 86400
    url = ('https://query1.finance.yahoo.com/v8/finance/chart/%s%s=X?period1=%d&period2=%d&interval=1d'
           % (FX_BASE if FX_BASE != 'USD' else '', FX_QUOTE, t0, t1))
    res = (json.loads(http_get(url, timeout=30)).get('chart') or {}).get('result') or []
    if not res:
        return {}
    ts = res[0].get('timestamp') or []
    closes = (((res[0].get('indicators') or {}).get('quote') or [{}])[0]).get('close') or []
    out = {}
    for t, c in zip(ts, closes):
        if isinstance(c, (int, float)) and c > 0:
            d = datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%d')
            if a <= d <= b:
                out[d] = c
    return out


def _fx_currency_api_jsdelivr(d):
    url = 'https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@%s/v1/currencies/%s.json' % (d, FX_BASE.lower())
    return (json.loads(http_get(url, timeout=15)).get(FX_BASE.lower()) or {}).get(FX_QUOTE.lower())


def _fx_currency_api_pages(d):   # 같은 데이터의 Cloudflare 미러 (jsDelivr가 막힐 때)
    url = 'https://%s.currency-api.pages.dev/v1/currencies/%s.json' % (d, FX_BASE.lower())
    return (json.loads(http_get(url, timeout=15)).get(FX_BASE.lower()) or {}).get(FX_QUOTE.lower())


FX_RANGE_SOURCES = [('Frankfurter(ECB)', _fx_frankfurter), ('Yahoo Finance', _fx_yahoo)]
FX_DAILY_SOURCES = [('currency-api(jsDelivr)', _fx_currency_api_jsdelivr), ('currency-api(Cloudflare)', _fx_currency_api_pages)]
FX_DAILY_MAX_DAYS = 60


def _try_range_sources(a, b):
    for name, fn in FX_RANGE_SOURCES:
        if name in FX_STATUS['down']:
            continue
        last_err = None
        for t in range(2):
            try:
                got = fn(a, b)
                if got:
                    FX_STATUS['used'][name] = FX_STATUS['used'].get(name, 0) + len(got)
                    return got
                last_err = '빈 응답'
            except Exception as e:
                last_err = e
            time.sleep(2 * (t + 1))
        print('  ! 환율 %s 실패 %s..%s: %s' % (name, a, b, last_err))
        FX_STATUS['down'].add(name)
    return {}


def _try_daily_sources(days):
    out = {}
    for d in sorted(days)[-FX_DAILY_MAX_DAYS:]:
        for name, fn in FX_DAILY_SOURCES:
            if name in FX_STATUS['down']:
                continue
            try:
                v = fn(d)
                if isinstance(v, (int, float)) and v > 0:
                    out[d] = v
                    FX_STATUS['used'][name] = FX_STATUS['used'].get(name, 0) + 1
                    break
            except Exception as e:
                FX_STATUS['dailyFails'][name] = FX_STATUS['dailyFails'].get(name, 0) + 1
                if FX_STATUS['dailyFails'][name] >= 3 and not FX_STATUS['used'].get(name):
                    print('  ! 환율 %s 실패: %s' % (name, e))
                    FX_STATUS['down'].add(name)
    return out


def _date_range(a, b):
    d0 = datetime.strptime(a, '%Y-%m-%d').date(); d1 = datetime.strptime(b, '%Y-%m-%d').date()
    out = []
    while d0 <= d1:
        out.append(d0.isoformat()); d0 += timedelta(days=1)
    return out


def fetch_usd_krw_rates(start_s, end_s):
    """start~end 구간의 {날짜: 환율}. 출처 목록을 차례로 시도하고, 다 안 되면 저장본으로 대체(없으면 {})."""
    _load_fx_cache()
    this_year = int(now_str()[:4])
    for y in range(int(start_s[:4]), int(end_s[:4]) + 1):
        a = max(start_s, '%d-01-01' % y)
        b = min(end_s, '%d-12-31' % y)
        key = (a, b)
        if key in _FX_FETCHED:
            continue
        _FX_FETCHED.add(key)
        # 지난 연도는 저장본에 12월 환율까지 있으면 다시 받지 않는다
        if y < this_year and any(d.startswith('%d-12' % y) for d in _FX_KNOWN if d != '__loaded__'):
            continue
        got = _try_range_sources(a, b)
        _FX_KNOWN.update(got)
        # 기간 출처로 못 받은 평일·최근 날짜는 일별 출처로 채움 (주말은 원래 환율이 없어 이어쓰기로 충분)
        missing = [d for d in _date_range(a, b)
                   if d not in _FX_KNOWN and datetime.strptime(d, '%Y-%m-%d').weekday() < 5]
        if missing and not got:
            _FX_KNOWN.update(_try_daily_sources(missing))
    rates = {d: v for d, v in _FX_KNOWN.items() if d != '__loaded__' and start_s <= d <= end_s}
    prev = [d for d in _FX_KNOWN if d != '__loaded__' and d < start_s]
    if prev and start_s not in rates:      # 구간 시작 전 마지막 환율로 이어쓰기
        rates[start_s] = _FX_KNOWN[max(prev)]
    return rates


def fx_note():
    """기본 출처(ECB) 말고 다른 출처나 저장본을 쓴 경우 화면에 띄울 안내 (정상이면 None)."""
    used = FX_STATUS['used']
    if not FX_STATUS['down'] and set(used) <= {'Frankfurter(ECB)'}:
        return None
    if used:
        return '환율 출처: ' + ', '.join('%s %d일' % (k, v) for k, v in used.items()) + \
               ' (기본 출처가 응답하지 않아 다른 출처를 함께 사용)'
    known = sorted(d for d in _FX_KNOWN if d != '__loaded__')
    if known:
        return '환율 사이트 응답이 없어 저장된 환율(%s까지)로 원화 환산했습니다. 이후 날짜는 마지막 환율을 이어서 씁니다.' % known[-1]
    return None


def fill_rate_series(dates, rate_map):
    out, last = {}, None
    for d in dates:
        if d in rate_map:
            last = rate_map[d]
        out[d] = last
    first_known = next((out[d] for d in dates if out[d] is not None), None)
    if first_known is not None:
        for d in dates:
            if out[d] is None:
                out[d] = first_known
            else:
                break
    return out


def now_str():
    from datetime import timezone
    return (datetime.now(timezone.utc) + timedelta(hours=9)).strftime('%Y-%m-%d %H:%M')  # KST


def build_payload(fetch_sheet_fn=read_vendor_series_for_vendor, fetch_fx_fn=fetch_usd_krw_rates):

    raw_by_vendor, all_dates = {}, set()
    for key, cfg in VENDOR_CONFIG.items():
        if cfg.get('optional'):
            try:
                by_date = fetch_sheet_fn(key, cfg)
            except Exception as e:
                print('  · %s: 아직 데이터 없음(탭 없음 또는 읽기 실패) — 이번 갱신에서 제외 (%s)' % (key, e))
                continue
            if not by_date:
                print('  · %s: 아직 데이터 없음 — 이번 갱신에서 제외' % key)
                continue
        else:
            by_date = fetch_sheet_fn(key, cfg)
        raw_by_vendor[key] = by_date
        all_dates.update(by_date.keys())

    date_keys = sorted(all_dates)
    if not date_keys:
        return {'dates': [], 'vendors': {}, 'generatedAt': now_str(), 'fxAvailable': False}

    dates = build_date_range(date_keys[0], date_keys[-1])

    needs_fx = any(VENDOR_CONFIG[k]['currency'] == 'USD' for k in raw_by_vendor)
    raw_rates = fetch_fx_fn(dates[0], dates[-1]) if needs_fx else {}
    fx_available = bool(raw_rates)
    rate_by_date = fill_rate_series(dates, raw_rates) if fx_available else {}

    vendors = {}
    for key, cfg in VENDOR_CONFIG.items():
        if key not in raw_by_vendor:   # optional 벤더가 아직 데이터 없음
            continue
        by_date = raw_by_vendor[key]
        arr_raw = [by_date.get(d) for d in dates]
        is_usd = cfg['currency'] == 'USD'
        converted = is_usd and fx_available
        if converted:
            arr = [(v * rate_by_date[d]) if (v is not None and rate_by_date.get(d)) else None
                   for v, d in zip(arr_raw, dates)]
        else:
            arr = arr_raw

        gaps = find_gaps(arr)
        present = [(i, v) for i, v in enumerate(arr) if v is not None]
        total = sum(v for _, v in present)
        latest = present[-1] if present else None
        prev = present[-2] if len(present) >= 2 else None

        vendors[key] = {
            'label': cfg['label'],
            'group': cfg['group'],
            'unit': cfg.get('unit_krw') if converted else cfg['unit'],
            'currency': 'KRW' if converted else cfg['currency'],
            'converted': converted,
            'data': arr,
            'dataUsd': arr_raw if is_usd else None,
            'gaps': gaps,
            'total': total,
            'latestDate': dates[latest[0]] if latest else None,
            'latestVal': latest[1] if latest else None,
            'latestValUsd': arr_raw[latest[0]] if (is_usd and latest) else None,
            'prevVal': prev[1] if prev else None,
            'prevValUsd': arr_raw[prev[0]] if (is_usd and prev) else None,
            'fxRateAtLatest': rate_by_date.get(dates[latest[0]]) if (converted and latest) else None,
            'daysWithData': len(present),
            'daysMissing': len(arr) - len(present),
        }

    fx_save = {d: v for d, v in _FX_KNOWN.items() if d != '__loaded__'}
    return {'dates': dates, 'vendors': vendors, 'generatedAt': now_str(),
            'fxAvailable': fx_available, 'needsFx': needs_fx,
            'fxNote': fx_note(), 'fxRates': fx_save}


APCORN_RAW_SHEET = 'APCORN_SSP_raw'
APCORN_RAW_COLS = {
    'date': 'report_date', 'pid': 'placement_id',
    'impressions': 'impression_value', 'clicks': 'click_value', 'cost': 'media_cost',
}
APCORN_MAP_SHEET = 'APCORN_SSP_ID'
APCORN_MAP_COLS = {'pid': 'Placement iD', 'name': '내용', 'os': 'OS'}


def fx_rates_list(dates, rate_by_date, fx_available):
    """날짜별 USD/KRW 환율(dates와 같은 순서). 화면에서 원화 금액을 달러로 되돌려 보여줄 때 쓴다."""
    if not fx_available:
        return None
    return [round(rate_by_date[d], 4) if rate_by_date.get(d) else None for d in dates]


def build_apcorn_ssp_payload(fetch_fn=None, fetch_fx_fn=None):
    """APCORN SSP 지면별 일자 매트릭스.

    raw 시트는 같은 (날짜, placement_id)가 report_type(광고 종류)별로 여러 행에
    걸쳐 있으므로 전부 합산한다. request_value/response_value는 쓰지 않는다
    (요청사항). report_type=1 행은 impression/click/media_cost가 모두 0이라
    합산해도 영향이 없다.

    media_cost는 USD라 통합 매출 화면과 동일하게 당일 환율로 원화 환산한다.

    지면명·OS는 별도 매핑 시트(APCORN_SSP_ID)에서 placement_id로 찾아 붙인다.
    매핑에 없는 지면도 절대 버리지 않고 '(미등록) <id>' 이름과 os='미지정'으로
    그대로 집계에 포함한다 — 매핑을 깜빡해도 매출이 조용히 사라지지 않도록.
    """
    fetch_fn = fetch_fn or read_sheet_rows_by_cols
    fetch_fx_fn = fetch_fx_fn or fetch_usd_krw_rates

    name_by_pid, os_by_pid = {}, {}
    for r in fetch_fn(APCORN_MAP_SHEET, APCORN_MAP_COLS):
        pid = _strip_leading_quote(r.get('pid'))
        pid = str(pid).strip() if pid is not None else ''
        if not pid:
            continue
        nm = r.get('name')
        os_v = r.get('os')
        if isinstance(nm, str) and nm.strip():
            name_by_pid[pid] = nm.strip()
        if isinstance(os_v, str) and os_v.strip():
            os_by_pid[pid] = os_v.strip()

    dates_set = set()
    by_pid = {}
    for r in fetch_fn(APCORN_RAW_SHEET, APCORN_RAW_COLS):
        d = normalize_date(r.get('date'))
        pid_raw = _strip_leading_quote(parse_gviz_value(r.get('pid')))
        if not d or pid_raw is None:
            continue
        pid = str(pid_raw).strip()
        if not pid:
            continue
        imp = _num_or_none(r.get('impressions')) or 0.0
        clk = _num_or_none(r.get('clicks')) or 0.0
        cost = _num_or_none(r.get('cost')) or 0.0

        dates_set.add(d)
        e = by_pid.setdefault(pid, {})
        prev = e.get(d)
        if prev:  # 같은 날짜의 다른 report_type 행 → 합산
            prev[0] += imp; prev[1] += clk; prev[2] += cost
        else:
            e[d] = [imp, clk, cost]

    if not dates_set:
        return {'dates': [], 'placements': [], 'unmappedIds': [],
                'fxAvailable': False, 'generatedAt': now_str()}

    dates = build_date_range(min(dates_set), max(dates_set))
    raw_rates = fetch_fx_fn(dates[0], dates[-1])
    fx_available = bool(raw_rates)
    rate_by_date = fill_rate_series(dates, raw_rates) if fx_available else {}

    placements, unmapped = [], []
    for pid, daily in by_pid.items():
        mapped = pid in name_by_pid
        if not mapped:
            unmapped.append(pid)
        imps, clks, revs = [], [], []
        for d in dates:
            v = daily.get(d)
            if v is None:
                imps.append(None); clks.append(None); revs.append(None); continue
            imps.append(v[0]); clks.append(v[1])
            rate = rate_by_date.get(d) if fx_available else None
            revs.append(v[2] * rate if rate else (None if fx_available else v[2]))
        placements.append({
            'id': pid,
            'name': name_by_pid.get(pid, '(미등록) ' + pid),
            'os': os_by_pid.get(pid, '미지정'),
            'mapped': mapped,
            'impressions': imps, 'clicks': clks, 'revenue': revs,
        })
    placements.sort(key=lambda p: -sum(v for v in p['revenue'] if v is not None))

    return {'dates': dates, 'placements': placements, 'unmappedIds': sorted(unmapped),
            'fxAvailable': fx_available, 'fxRates': fx_rates_list(dates, rate_by_date, fx_available),
            'generatedAt': now_str()}


# ---------------------------------------------------------------------------
# 지면 생애주기 (앱 출시에 따른 연동/제거 이력)
# ---------------------------------------------------------------------------
# 운영자가 직접 관리하는 시트. 매출 데이터만으로는 "매출이 0이다"까지만 알 수 있고
# 그게 제거된 건지, 송출을 멈춘 건지, 장애인지 구분할 수 없어서 따로 기록한다.
LIFECYCLE_SHEETS = {
    'apcorn':  'APCORN_SSP_ID',
    'mobwith': 'Mobwith_ID',
}
LIFECYCLE_SPEC = {
    'pid':      ['Placement iD', 'Placement ID', 'Placement ID (S)',
                 's값(Placement ID)', 's값', 'placement_id'],
    'name':     ['내용', '지면명', '지면명 (Placement Name)'],
    'os':       ['OS', 'OS (Platform)'],
    'firstVer': ['최초 연동 버전'],
    'start':    ['시작 시점', '시작시점'],
    'ticket':   ['연동 티켓', '연동티켓'],
    'end':      ['종료 시점', '종료시점'],
    'lastVer':  ['마지막 버전', '마지막버전'],
    'reason':   ['종료 사유', '종료사유'],
    'status':   ['상태'],
}

ST_LIVE      = '운영 중'
ST_LEGACY    = '구버전 송출 중'          # 신규 버전에선 빠졌지만 구버전에서 송출 중
ST_PAUSED    = '송출 중지'
ST_ENDED     = '종료'
ST_PLANNED   = '운영 예정'
ST_ENDING    = '종료 예정'
ST_NEVER     = '미송출'
ST_CHECK     = '확인 필요: 시작 시점'


def _s(v):
    """셀 값을 비교 가능한 문자열로. 숫자 ID가 10896120.0으로 들어오는 경우와
    앞에 실수로 붙은 홑따옴표(')도 정리한다 (_strip_leading_quote 참고)."""
    v = _strip_leading_quote(parse_gviz_value(v))
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def derive_status(start, end, last_ver):
    """시트의 '상태' 컬럼이 비어 있을 때 쓰는 폴백. 시트 수식과 같은 규칙."""
    has_start, has_end, has_last = bool(start), bool(end), bool(last_ver)
    if not has_start and not has_end:
        return ST_NEVER
    if not has_start:
        return ST_CHECK
    if '예정' in start:
        return ST_PLANNED
    if '예정' in end:
        return ST_ENDING
    if not has_end and not has_last:
        return ST_LIVE
    if not has_end:
        return ST_LEGACY
    if not has_last:
        return ST_PAUSED
    return ST_ENDED


def read_lifecycle(vendor, fetch_fn=None):
    """지면 생애주기 시트를 {placement_id: {...}}로 읽는다."""
    sheet = LIFECYCLE_SHEETS[vendor]
    rows = read_sheet_rows_flex(sheet, LIFECYCLE_SPEC, required=['pid'], fetch_fn=fetch_fn)
    out = {}
    for r in rows:
        pid = _s(r.get('pid'))
        if not pid:
            continue
        start, end, last_ver = _s(r.get('start')), _s(r.get('end')), _s(r.get('lastVer'))
        status = _s(r.get('status')) or derive_status(start, end, last_ver)
        out[pid] = {
            'name': _s(r.get('name')), 'os': _s(r.get('os')),
            'firstVer': _s(r.get('firstVer')), 'start': start, 'ticket': _s(r.get('ticket')),
            'end': end, 'lastVer': last_ver, 'reason': _s(r.get('reason')),
            'status': status,
        }
    return out


RECENT_DAYS = 7


def check_lifecycle(placements, lifecycle, dates, rev_key='revenue'):
    """시트에 적힌 상태와 실제 매출 데이터가 어긋나는 곳을 찾는다.

    기록만으로는 틀렸는지 알 수 없고, 데이터만으로는 왜 그런지 알 수 없다.
    둘을 맞대봐야 "내렸다고 적어뒀는데 아직 돈이 들어오는" 경우가 드러난다.

    placements의 각 항목에 lifecycle 정보를 붙이고, 어긋난 목록을 돌려준다.
    """
    def rev_of(p, i):
        if rev_key in p:
            v = p[rev_key][i]
            return v if v is not None else 0.0
        # Mobwith B는 광고유형별로 나뉘어 있어 합쳐서 본다
        total, seen = 0.0, False
        for bt in (p.get('byType') or {}).values():
            v = bt['revenue'][i]
            if v is not None:
                total += v; seen = True
        return total if seen else 0.0

    n = len(dates)
    lo = max(0, n - RECENT_DAYS)
    issues = []
    seen_pids = set()

    for p in placements:
        pid = _s(p.get('id'))
        seen_pids.add(pid)
        lc = lifecycle.get(pid)
        recent = sum(rev_of(p, i) for i in range(lo, n))
        total = sum(rev_of(p, i) for i in range(n))
        label = (lc or {}).get('name') or p.get('name') or pid

        if lc is None:
            p['lifecycle'] = None
            p['status'] = '시트 미등록'
            issues.append({
                'level': 'alert', 'kind': '시트 미등록', 'id': pid, 'name': label,
                'detail': '매출 데이터에는 있는데 생애주기 시트에 없습니다. 시트에 행을 추가해주세요.',
                'recent': round(recent),
            })
            continue

        p['lifecycle'] = lc
        p['status'] = lc['status']
        st = lc['status']

        if st in (ST_ENDED, ST_PAUSED) and recent > 0:
            issues.append({
                'level': 'alert', 'kind': '종료 기록인데 매출 발생', 'id': pid, 'name': label,
                'detail': '시트에는 "%s"으로 적혀 있는데 최근 %d일 매출이 있습니다. '
                          '기록이 틀렸거나 실제로 안 내려갔을 수 있어요.' % (st, RECENT_DAYS),
                'recent': round(recent),
            })
        elif st == ST_PLANNED and recent > 0:
            issues.append({
                'level': 'alert', 'kind': '예정인데 이미 매출', 'id': pid, 'name': label,
                'detail': '시작 시점이 예정으로 적혀 있는데 이미 매출이 발생했습니다. '
                          '시작 시점을 확정값으로 바꿔주세요.',
                'recent': round(recent),
            })
        elif st == ST_NEVER and recent > 0:
            issues.append({
                'level': 'alert', 'kind': '미송출인데 매출 발생', 'id': pid, 'name': label,
                'detail': '송출 이력이 없다고 적혀 있는데 매출이 있습니다.',
                'recent': round(recent),
            })
        elif st == ST_LIVE and recent == 0 and total > 0:
            issues.append({
                'level': 'alert', 'kind': '운영 중인데 매출 없음', 'id': pid, 'name': label,
                'detail': '운영 중으로 적혀 있는데 최근 %d일 매출이 0원입니다. '
                          '조용히 빠졌거나 송출이 멈췄을 수 있어요.' % RECENT_DAYS,
                'recent': 0,
            })
        elif st == ST_LEGACY:
            issues.append({
                'level': 'info', 'kind': '구버전 송출 중', 'id': pid, 'name': label,
                'detail': '신규 버전에서는 제거됐지만 구버전 사용자에게 아직 송출 중입니다. '
                          '(마지막 버전 %s)' % (lc.get('lastVer') or '-'),
                'recent': round(recent),
            })

    # 시트에는 운영 중인데 매출 데이터에 아예 안 나타나는 지면
    for pid, lc in lifecycle.items():
        if pid in seen_pids:
            continue
        if lc['status'] in (ST_LIVE, ST_LEGACY):
            issues.append({
                'level': 'alert', 'kind': '데이터에 없음', 'id': pid,
                'name': lc.get('name') or pid,
                'detail': '시트에는 "%s"인데 매출 데이터에 한 번도 나타나지 않습니다.' % lc['status'],
                'recent': 0,
            })

    order = {'alert': 0, 'info': 1}
    issues.sort(key=lambda x: (order.get(x['level'], 9), -x.get('recent', 0)))
    return issues


def status_counts(placements):
    c = {}
    for p in placements:
        c[p.get('status') or '미상'] = c.get(p.get('status') or '미상', 0) + 1
    return c


def report_lifecycle(sheet_name, lifecycle, payload):
    """Actions 로그에 생애주기 대조 결과를 찍는다. 화면을 안 봐도 로그만으로
    무엇이 어긋났는지 알 수 있도록."""
    if not lifecycle:
        print('  ! %s 시트를 읽지 못했습니다 — 생애주기 대조를 건너뜁니다.' % sheet_name)
        return
    counts = payload.get('lifecycleCounts', {})
    print('  %s: %d개 지면 기록됨 | %s' % (
        sheet_name, len(lifecycle),
        ', '.join('%s %d' % (k, v) for k, v in sorted(counts.items(), key=lambda x: -x[1]))))
    issues = payload.get('lifecycleIssues', [])
    alerts = [x for x in issues if x['level'] == 'alert']
    infos = [x for x in issues if x['level'] == 'info']
    if alerts:
        print('  ! 확인이 필요한 지면 %d건' % len(alerts))
        for x in alerts:
            print('     [%s] %s (최근 %d일 매출 %s원)' % (
                x['kind'], x['name'][:45], RECENT_DAYS, format(x.get('recent', 0), ',')))
    if infos:
        print('  · 참고 %d건' % len(infos))
        for x in infos:
            print('     [%s] %s (최근 %d일 매출 %s원)' % (
                x['kind'], x['name'][:45], RECENT_DAYS, format(x.get('recent', 0), ',')))
    if not alerts and not infos:
        print('  · 기록과 데이터가 모두 일치합니다.')


# ---------------------------------------------------------------------------
# ADOP(테크랩스) 지면별 상세 — adop.json
# ---------------------------------------------------------------------------
# 계정이 둘이다. 원본(raw) 탭은 매체·네트워크·광고단위별로 한 줄씩이고, 요약 탭은 날짜별 합계.
ADOP_ACCOUNTS = [
    # share = 매체 몫(수수료 제외). 화면의 정산금액에만 적용하고, 요약 탭↔raw 대조는 원본(수수료 포함) 그대로 비교한다.
    {'account': '점신',   'raw': 'ADOP_raw',        'summary': 'ADOP',        'share': 0.7},
    {'account': 'Bidmad', 'raw': 'ADOP_Bidmad_raw', 'summary': 'ADOP_Bidmad', 'share': 0.9},
    # optional: 탭이 아직 없으면 계정 목록에서 빼고 '읽기 실패' 경고도 띄우지 않는다
    {'account': 'Blomics', 'raw': 'ADOP_Blomics_raw', 'summary': 'ADOP_Blomics', 'share': 0.9, 'optional': True},
    {'account': '아바티',  'raw': 'ADOP_Avatye_raw',  'summary': 'ADOP_Avatye',  'share': 0.9, 'optional': True},
]
ADOP_RAW_SPEC = {
    'date':       ['date'],          # Bidmad raw에만 있음 (스크립트가 넣는 기준일)
    'sdate':      ['sdate'],
    'comIdx':     ['comIdx'],
    'comName':    ['comName'],
    'netComIdx':  ['netComIdx'],
    'netComName': ['netComName'],
    'unitName':   ['unitName'],
    'pv':         ['pv'],
    'clk':        ['clk'],
    'rev':        ['mediaRevNo'],
    'zoneNo':     ['zoneNo'],
    'areaIdx':    ['areaIdx'],
}
# 요약 탭 합계와 원본 합계가 이 이상(USD) 다르면 경고
ADOP_RECONCILE_TOL_USD = 0.01


def _adop_num(v):
    """ADOP API는 pv/clk/mediaRevNo를 문자열("1100", "12.00")로 주기도 한다.
    시트에 문자열로 남아 있어도 숫자로 읽는다. (공용 _num_or_none은 숫자 셀만 받음)"""
    n = _num_or_none(v)
    if n is not None:
        return n
    v = _strip_leading_quote(parse_gviz_value(v))
    if isinstance(v, str):
        try:
            return float(v.replace(',', '').strip())
        except ValueError:
            return None
    return None


# ADOP unitName 정리 (2026-11, 테크랩스 확인)
# 같은 지면이 네트워크(AdMob·Fyber·Pangle)나 설정에 따라 이름 앞뒤에 표기가 붙어 따로 잡힌다.
# 표기를 떼고 '원래 지면 이름'으로 합친다. (11/2 기준 217개 이름 → 74개 지면)
#   Fyber : '티머니GO-택시고속시외따릉이킥보드_' + 지면 + '_해시7자리_ControlGroup_숫자'
#   Pangle: 지면 + '_자동모드' / '_CP_AUTO' / '_CP_BF'
#   공통  : '_백필', '_3', '_CP_03.00', '_CP' 같은 꼬리표
#   '…_AOS_전면_CP_BF' / '…_AOS_전면_공통(_백필)'은 같은 공통 백필 단위라 '…_AOS_전면_CP_BF'로 맞춘다.
# 새 표기가 생기면 _ADOP_TAIL에 추가하면 된다.
_ADOP_PREFIX = re.compile(r'^티머니GO-택시고속시외따릉이킥보드_')
_ADOP_CONTROL = re.compile(r'(?:_[0-9a-f]{6,8})?[\s_\-]*\(?\s*control[\s_\-]*group\s*\)?(?:[\s_\-]*\d+)?', re.I)
_ADOP_HASH = re.compile(r'_[0-9a-f]{7}$')
_ADOP_TAIL = re.compile(r'_(?:자동모드|백필|CP_AUTO|CP_BF|AUTO|BF|CP|\d{1,2}(?:\.\d{1,2})?)$', re.I)
_ADOP_GENERIC = re.compile(r'_(AOS|iOS|IOS)_(리워드|전면)(?:_공통)?$')


def adop_unit_name(unit):
    s = _ADOP_PREFIX.sub('', str(unit).strip())
    s = _ADOP_CONTROL.sub('', s)
    s = _ADOP_HASH.sub('', s)
    prev = None
    while prev != s:          # 꼬리표가 여러 개 붙은 경우(_CP_03.00 등) 다 떼질 때까지
        prev = s
        s = _ADOP_TAIL.sub('', s)
    s = _ADOP_GENERIC.sub(lambda m: '_%s_%s_CP_BF' % (m.group(1), m.group(2)), s)
    return s.strip('_ ') or str(unit)


def _adop_rows(sheet, fetch_fn=None):
    """raw 탭을 읽어 (정규화된 행 리스트, 중복으로 버린 행 수)를 돌려준다.

    ADOP_raw는 같은 날짜를 다시 돌리면 행이 그대로 한 번 더 쌓이는 구조(append)라
    중복이 있을 수 있다. 날짜+매체+네트워크+지면+zone+area가 같으면 같은 행으로 보고
    마지막 것만 남긴다 — 그대로 더하면 매출이 두 배로 잡힌다."""
    rows = read_sheet_rows_flex(sheet, ADOP_RAW_SPEC, required=['unitName', 'rev'],
                                fetch_fn=fetch_fn)
    uniq = {}
    for r in rows:
        d = normalize_date(r.get('date')) or normalize_date(r.get('sdate'))
        unit = _s(r.get('unitName'))
        if not d or not unit:
            continue
        key = (d, _s(r.get('comIdx')), _s(r.get('netComIdx')), unit,
               _s(r.get('zoneNo')), _s(r.get('areaIdx')), _s(r.get('netComName')))
        uniq[key] = {
            'date': d, 'unit': adop_unit_name(unit),   # control group 표기는 떼고 원래 지면으로 합침
            'media': _s(r.get('comName')),
            'net': _s(r.get('netComName')) or '(네트워크 미상)',
            'pv': _adop_num(r.get('pv')) or 0.0,
            'clk': _adop_num(r.get('clk')) or 0.0,
            'rev': _adop_num(r.get('rev')) or 0.0,
        }
    return list(uniq.values()), len(rows) - len(uniq)


def build_adop_payload(fetch_fn=None, fetch_fx_fn=None, summary_fn=None):
    """ADOP 두 계정의 raw 탭을 합쳐 지면(계정·매체·unitName)별 × 네트워크별 일별 지표를 만든다.

    - 정산금액 = mediaRevNo × 계정별 매체 몫(share, 수수료 제외). USD라 APCORN과 똑같이 당일 환율로 원화 환산한다.
    - 네트워크(netComName)는 합쳐버리지 않고 지면 안에 byNet으로 따로 들고 있다가
      화면에서 네트워크 필터로 골라 볼 수 있게 한다.
    - 요약 탭(ADOP / ADOP_Bidmad / ADOP_Blomics / ADOP_Avatye) 날짜별 합계와 raw 합계를 대조해서 어긋난 날을 남긴다."""
    fetch_fx_fn = fetch_fx_fn or fetch_usd_krw_rates
    summary_fn = summary_fn or (lambda sheet: read_vendor_series(sheet, 'date', 'mediaRevNo'))

    all_rows, loaded, dup_total, active_accounts = [], {}, 0, []
    for src in ADOP_ACCOUNTS:
        try:
            rows, dups = _adop_rows(src['raw'], fetch_fn=fetch_fn)
        except Exception as e:  # 한 계정 탭을 못 읽어도 나머지 계정은 보여준다
            print('  %s %s 읽기 실패: %s' % ('·' if src.get('optional') else '!', src['raw'], e))
            rows, dups = [], 0
        if src.get('optional') and not rows:
            continue   # 아직 연동 전인 계정 — 화면에 나타나지 않게
        active_accounts.append(src['account'])
        loaded[src['account']] = bool(rows)
        dup_total += dups
        for r in rows:
            r['account'] = src['account']
            r['share'] = src.get('share', 1.0)
        all_rows.extend(rows)

    if not all_rows:
        return {'dates': [], 'accounts': active_accounts, 'networks': [],
                'placements': [], 'reconcile': [], 'duplicateRows': dup_total,
                'loaded': loaded, 'fxAvailable': False, 'generatedAt': now_str()}

    dates = build_date_range(min(r['date'] for r in all_rows), max(r['date'] for r in all_rows))
    raw_rates = fetch_fx_fn(dates[0], dates[-1])
    fx_available = bool(raw_rates)
    rate_by_date = fill_rate_series(dates, raw_rates) if fx_available else {}
    idx = {d: i for i, d in enumerate(dates)}
    n = len(dates)

    # 지면 = 계정 + 매체(comName) + unitName. 같은 이름이 계정/매체가 달라도 섞이지 않게.
    by_id, net_rev = {}, {}
    raw_sum_usd = {}  # (account, date) -> USD 합계 (요약 탭 대조용)
    for r in all_rows:
        pid = '%s|%s|%s' % (r['account'], r['media'], r['unit'])
        p = by_id.setdefault(pid, {'id': pid, 'name': r['unit'], 'media': r['media'],
                                   'account': r['account'], 'byNet': {}})
        cell = p['byNet'].setdefault(r['net'], {'impressions': [None] * n,
                                                 'clicks': [None] * n, 'revenue': [None] * n})
        i = idx[r['date']]
        rate = rate_by_date.get(r['date']) if fx_available else 1.0
        rev = r['rev'] * r.get('share', 1.0) * rate if rate else None   # 매체 몫(수수료 제외)
        for k, v in (('impressions', r['pv']), ('clicks', r['clk']), ('revenue', rev)):
            if v is None:
                continue
            cell[k][i] = (cell[k][i] or 0.0) + v
        net_rev[r['net']] = net_rev.get(r['net'], 0.0) + (rev or 0.0)
        k2 = (r['account'], r['date'])
        raw_sum_usd[k2] = raw_sum_usd.get(k2, 0.0) + r['rev']

    def total_rev(p):
        return sum(v for c in p['byNet'].values() for v in c['revenue'] if v is not None)
    placements = sorted(by_id.values(), key=lambda p: -total_rev(p))
    networks = sorted(net_rev, key=lambda k: -net_rev[k])

    # 요약 탭 vs raw 대조 — raw가 빠졌거나(수집 실패) 중복으로 부풀었으면 여기서 드러난다.
    reconcile = []
    for src in ADOP_ACCOUNTS:
        acc = src['account']
        if not loaded.get(acc):
            continue
        try:
            summary = summary_fn(src['summary']) or {}
        except Exception as e:
            print('  ! %s 요약 탭 읽기 실패: %s' % (src['summary'], e))
            continue
        acc_dates = sorted({d for (a, d) in raw_sum_usd if a == acc} | set(summary))
        for d in acc_dates:
            if d < dates[0] or d > dates[-1]:
                continue
            s_v, r_v = summary.get(d), raw_sum_usd.get((acc, d))
            if s_v is None and r_v is None:
                continue
            if s_v is None or r_v is None or abs(s_v - r_v) > ADOP_RECONCILE_TOL_USD:
                reconcile.append({'account': acc, 'date': d,
                                  'summary': None if s_v is None else round(s_v, 2),
                                  'raw': None if r_v is None else round(r_v, 2),
                                  'diff': round((r_v or 0) - (s_v or 0), 2)})

    return {'dates': dates, 'accounts': active_accounts,
            'networks': networks, 'placements': placements, 'reconcile': reconcile,
            'duplicateRows': dup_total, 'loaded': loaded,
            'fxAvailable': fx_available, 'fxRates': fx_rates_list(dates, rate_by_date, fx_available),
            'generatedAt': now_str()}


# ---------------------------------------------------------------------------
# NBT 애디슨 상세 — nbt.json (단계별 지표, 2026-12)
# ---------------------------------------------------------------------------
# 총매출과 지급 리워드는 파일에 싣지 않는다. 저장소가 공개라 리워드 비율이 드러나기 때문.
# 대신 통합 매출과 같은 값(매출 - 지급 리워드 = 티머니 몫)만 넣는다.
# 머리글은 글자 그대로 맞춘다. read_sheet_rows_flex는 괄호를 떼고 비교해서
# '참여'와 '참여(유니크)'를 같은 칸으로 읽기 때문에 여기서는 쓰지 않는다.
ADISON_COLS = {
    'date': '날짜', 'imp': '노출', 'clk': '클릭', 'part': '참여',
    'uniq': '참여(유니크)', 'act': '액션', 'gross': '매출', 'reward': '지급 리워드',
}


def build_nbt_payload(fetch_fn=None):
    by_date = {}
    cols, raw = (fetch_fn or fetch_sheet_rows)('NBT_Adison')
    cols = [str(c).strip() for c in cols]
    missing = [h for h in ADISON_COLS.values() if h not in cols]
    if missing:
        raise RuntimeError('NBT_Adison 탭에 머리글이 없습니다: %s' % ', '.join(missing))
    idx = {k: cols.index(h) for k, h in ADISON_COLS.items()}
    rows = [{k: (r[i] if i < len(r) else None) for k, i in idx.items()} for r in raw]
    for r in rows:
        d = normalize_date(r.get('date'))
        if not d:
            continue
        v = {k: _num_or_none(r.get(k)) for k in ('imp', 'clk', 'part', 'uniq', 'act', 'gross', 'reward')}
        if v['gross'] is None or v['reward'] is None:
            continue
        v['net'] = v['gross'] - v['reward']
        by_date[d] = v   # 같은 날짜가 여러 줄이면 마지막 줄 사용
    keys = sorted(by_date)
    dates = build_date_range(keys[0], keys[-1]) if keys else []
    return {'dates': dates,
            'adison': {k: [by_date[d][k] if d in by_date else None for d in dates]
                       for k in ('imp', 'clk', 'part', 'uniq', 'act', 'net')},
            'generatedAt': now_str()}


if __name__ == '__main__':
    payload = build_payload()
    with open('data.json', 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)
    print('wrote data.json: %d dates, %d vendors' % (
        len(payload.get('dates', [])), len(payload.get('vendors', {}))))

    mobwith_a = build_mobwith_daily_payload()
    mobwith_b = build_mobwith_b_payload()

    # B(광고유형별 합계) vs A/C(시트 값) 대조 — 어긋나면 화면에 경고로 띄운다
    issues = reconcile_mobwith(mobwith_a, mobwith_b)
    mobwith_a['reconcile'] = issues
    mobwith_b['reconcile'] = issues

    with open('mobwith-a.json', 'w', encoding='utf-8') as f:
        json.dump(mobwith_a, f, ensure_ascii=False)
    print('wrote mobwith-a.json: %d dates (SSP/직광고/전체)' % len(mobwith_a.get('dates', [])))

    # 지면 생애주기 시트와 대조 — 기록과 실제 매출이 어긋나는 곳 찾기
    mw_life = read_lifecycle('mobwith')
    mobwith_b['lifecycleIssues'] = check_lifecycle(
        mobwith_b.get('placements', []), mw_life, mobwith_b.get('dates', []))
    mobwith_b['lifecycleCounts'] = status_counts(mobwith_b.get('placements', []))
    mobwith_b['lifecycleLoaded'] = bool(mw_life)

    with open('mobwith-b.json', 'w', encoding='utf-8') as f:
        json.dump(mobwith_b, f, ensure_ascii=False)
    print('wrote mobwith-b.json: %d placements, 광고유형 %s' % (
        len(mobwith_b.get('placements', [])), mobwith_b.get('adTypes', [])))
    report_lifecycle('Mobwith_ID', mw_life, mobwith_b)
    if issues:
        diffs = [abs(x['diff']) for x in issues]
        print('  ! A/C와 B 합계가 어긋나는 날 %d건 (차이 최소 %.2f원 ~ 최대 %.2f원)' % (
            len(issues), min(diffs), max(diffs)))
        for x in sorted(issues, key=lambda x: -abs(x['diff'])):
            print('     %s %-4s 시트=%s 히트맵=%s 차이=%s' % (
                x['date'], x['type'], x['sheet'], x['heatmap'], x['diff']))

    apcorn = build_apcorn_ssp_payload()
    ap_life = read_lifecycle('apcorn')
    apcorn['lifecycleIssues'] = check_lifecycle(
        apcorn.get('placements', []), ap_life, apcorn.get('dates', []))
    apcorn['lifecycleCounts'] = status_counts(apcorn.get('placements', []))
    apcorn['lifecycleLoaded'] = bool(ap_life)

    with open('apcorn-ssp.json', 'w', encoding='utf-8') as f:
        json.dump(apcorn, f, ensure_ascii=False)
    print('wrote apcorn-ssp.json: %d placements' % len(apcorn.get('placements', [])))
    report_lifecycle('APCORN_SSP_ID', ap_life, apcorn)

    # ADOP 지면별 상세. 새로 붙인 기능이라 여기서 뭐가 터져도 위의 다른 JSON들은 이미 저장된 상태로 둔다.
    try:
        adop = build_adop_payload()
        with open('adop.json', 'w', encoding='utf-8') as f:
            json.dump(adop, f, ensure_ascii=False)
        print('wrote adop.json: %d placements, 네트워크 %d개, 계정 로드 %s' % (
            len(adop['placements']), len(adop['networks']), adop['loaded']))
        if adop['duplicateRows']:
            print('  · raw 중복 행 %d개는 하나로 합쳐서 집계했습니다.' % adop['duplicateRows'])
        for x in adop['reconcile']:
            print('  ! ADOP %s %s 요약탭=%s raw합계=%s (USD)' % (
                x['account'], x['date'], x['summary'], x['raw']))
    except Exception as e:
        print('  ! adop.json 생성 실패: %s' % e)

    # NBT 애디슨 상세. ADOP와 마찬가지로 실패해도 다른 JSON은 그대로 둔다.
    try:
        ow = build_nbt_payload()
        if not ow['dates']:
            raise RuntimeError('NBT_Adison 탭에서 읽은 행이 없습니다')
        with open('nbt.json', 'w', encoding='utf-8') as f:
            json.dump(ow, f, ensure_ascii=False)
        print('wrote nbt.json: %s ~ %s' % (ow['dates'][0], ow['dates'][-1]))
    except Exception as e:
        print('  ! nbt.json 생성 실패: %s' % e)
