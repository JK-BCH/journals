# meeting-radar

학회 일정과 저널 스페셜이슈·게스트에디터 모집을 `index.html` 한 페이지로 보여준다. 유료 API는 쓰지 않는다.

## 갱신

```
D:\Litdb\.venv\Scripts\python.exe collect.py   # 수집
D:\Litdb\.venv\Scripts\python.exe build.py     # index.html 생성
```

필요 패키지: `pip install -r requirements.txt`

## 파일

| 파일 | 역할 |
|---|---|
| `conferences.yaml` | 학회 날짜와 마감. 공식 페이지에서 확인한 값만 직접 적는다 |
| `journals.yaml` | 추적할 저널과 관심 키워드 |
| `manual.yaml` | 메일로 받은 소식을 직접 추가 |
| `impact_factors.yaml` | IF 표. `python update_if.py <JCR 엑셀> <연도>`로 만든다(`openpyxl` 필요) |
| `collect.py` | 수집 → `data/` |
| `build.py`, `template.html` | `index.html` 생성 |

## 동작

- 학회 날짜는 자동으로 바뀌지 않는다. 공식 페이지에서 `expect` 문구가 사라지면 "페이지 변경됨"이 뜨고, 사람이 확인해 고친다.
- 자동 접속을 막는 사이트는 우회하지 않는다. `type: manual`로 두고 직접 추가한다.
- `관심`·`숨김`은 그 브라우저에만 저장된다.
