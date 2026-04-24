# FloorForge

도면 이미지를 업로드하면 자동으로 3D GLB 파일을 생성해주는 파이프라인 서비스입니다.

## 아키텍처

```
Frontend (Next.js) → Gateway (FastAPI) → Worker (Blueprint 파이프라인)
                          ↓                        ↓
                     PostgreSQL              MinIO (파일 저장)
                     Redis (Queue)
```

## 주요 기능

- 도면 이미지 업로드 → 3D GLB 자동 생성
- 파이프라인 단계별 시각화 (전처리 → 벽 인식 → 방 감지 → OCR)
- 잡 목록 및 결과 뷰어 (3D 메쉬 + 전처리 단계 탭)

## 실행 방법

### 1. 환경변수 설정

```bash
cp .env.example .env
# .env 파일 수정 (DB, MinIO, Redis 접속 정보 등)

cp frontend/.env.local.example frontend/.env.local
# NEXT_PUBLIC_API_BASE 설정
```

### 2. Docker Compose 실행

```bash
docker compose up -d
```

### 3. 접속

- Frontend: `http://localhost:3000`
- API: `http://localhost:18081`

## 개발 환경

- Python 3.12 + uv
- Next.js 14 (App Router)
- PostgreSQL + Redis + MinIO
- Docker Compose

## 테스트

```bash
docker compose run --rm gateway uv run pytest tests/ -v
```
