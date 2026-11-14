# Income Classifier Lab

`labs/income`은 4장부터 6장까지의 소득 분류 실습을 담습니다.

- [4장: 학습과 모델 관리](docs/chapter4.md)
- [5장: 배치 추론 파이프라인](docs/chapter5.md)
- [6장: 온라인 서빙과 모니터링](docs/chapter6.md)

```bash
uv sync --locked
uv run ruff check src tests
uv run pytest -q
```

6장 구현은 전달받은 실습 자료와 [저자 코드](https://github.com/practical-mlops/chapter-6)를 바탕으로 현재 API에 맞췄습니다.
