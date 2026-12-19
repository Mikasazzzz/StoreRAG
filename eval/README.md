# KnowFlow 评测

评测目录按四类保留：

1. DuRetrieval 检索与 Reranker。
2. Basic RAG / Agentic RAG 端到端对比。
3. LLM 固定上下文、自动评分与人工复核。
4. RGB 噪声鲁棒性和拒答。

## 1. DuRetrieval 检索评测

固定样本：

- Query：200。
- Corpus：10,000。
- 正例 qrels：986。
- 随机种子：42。

准备数据：

```powershell
.\.venv\Scripts\python.exe -m eval.prepare_duretrieval
.\.venv\Scripts\python.exe -m eval.validate_duretrieval
```

首次构建独立 FAISS 索引：

```powershell
.\.venv\Scripts\python.exe -m eval.build_duretrieval_index
```

### 三策略基线

```powershell
.\.venv\Scripts\python.exe -m eval.duretrieval_benchmark
```

默认比较：

- Dense：`dense_k=10, top_k=10`
- BM25：`bm25_k=10, top_k=10`
- Hybrid：`10 + 10`, `rrf_k=60`, `top_k=10`

输出：

```text
eval/results/duretrieval_200_comparison.json
```

### Dense + Reranker

本地模型：

```text
models/bge-reranker-base
```

执行：

```powershell
.\.venv\Scripts\python.exe -m eval.duretrieval_benchmark `
  --include-rerank `
  --rerank-candidate-k 20 `
  --output eval/results/rerank_cpu_200.json
```

该实验是 Dense 召回 20 个候选后重排到 Top-10。

### Hybrid + Reranker

```powershell
.\.venv\Scripts\python.exe -m eval.duretrieval_benchmark `
  --include-rerank `
  --include-hybrid-rerank `
  --rerank-candidate-k 20 `
  --output eval/results/hybrid_rerank_cpu_200.json
```

CPU 上的 BGE reranker-base 推理明显慢于检索，实验耗时主要来自 CrossEncoder。

## 2. Basic / Agentic 端到端对比

先启动 KnowFlow 服务，再执行真实接口对比：

```powershell
.\.venv\Scripts\python.exe -m eval.comparison_runner `
  --limit 10 `
  --strategy dense `
  --output eval/results/e2e_10.json
```

离屏自动分析，不调用 LLM：

```powershell
.\.venv\Scripts\python.exe -m eval.e2e_auto_analyze `
  --input eval/results/e2e_10.json `
  --output eval/results/e2e_10_analysis.json
```

用例位于 `eval/e2e_cases.py`。

## 3. LLM 固定上下文评测

用例位于：

```text
eval/cases/llm_integration.jsonl
eval/cases/llm_counterfactual.jsonl
```

生成固定上下文答案：

```powershell
.\.venv\Scripts\python.exe -m eval.llm_fixed_suite `
  --task integration `
  --resume
```

确定性要点覆盖评分：

```powershell
.\.venv\Scripts\python.exe -m eval.llm_auto_score `
  --input eval/results/llm_integration_8.jsonl `
  --output eval/results/llm_auto_score.json
```

LLM-as-Judge：

```powershell
.\.venv\Scripts\python.exe -m eval.llm_auto_judge `
  --input eval/results/llm_ab_20.jsonl `
  --output eval/results/llm_auto_judge_all.jsonl
```

人工复核表：

```powershell
.\.venv\Scripts\python.exe -m eval.llm_manual_review review `
  --input eval/results/llm_ab_20.jsonl
```

注意：关键词覆盖率和 LLM-as-Judge 都不能等同于人工确认的事实正确率。

## 4. RGB 噪声与拒答

构造 0%、40%、80% 噪声上下文：

```powershell
.\.venv\Scripts\python.exe -m eval.rgb_context_builder
```

使用固定上下文调用当前 LLM：

```powershell
.\.venv\Scripts\python.exe -m eval.rgb_generation_benchmark
```

100% 负例拒答实验：

```powershell
.\.venv\Scripts\python.exe -m eval.rgb_rejection_pipeline all
```

已有 `rgb_generation_1.0.jsonl` 时流水线不会重复调用 LLM。

最终人工复核与汇总：

```powershell
.\.venv\Scripts\python.exe -m eval.rgb_finalize_review
```

## 5. 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

评测相关测试：

- `tests/test_metrics.py`
- `tests/test_rrf.py`
- `tests/test_benchmark_data.py`
- `tests/test_retrieval_configuration.py`
- `tests/test_llm_eval_suite.py`
- `tests/test_rgb_eval_workflow.py`
- `tests/test_rgb_scoring.py`

## 6. 保留的最终结果

检索：

- `duretrieval_200_comparison.json`
- `rerank_cpu_200.json`
- `hybrid_rerank_cpu_200.json`
- `duretrieval_error_analysis.json`
- `pool_*.json`
- `weighted_rrf_experiment.json`

端到端：

- `e2e_10.json`
- `e2e_10_analysis.json`

LLM：

- `llm_ab_20.jsonl`
- `llm_ab_20_review.csv`
- `llm_integration_8.jsonl`
- `llm_counterfactual_6pairs.jsonl`
- `llm_auto_judge_all.jsonl`
- `llm_auto_judge_all_summary.json`

RGB：

- `rgb_context_0.0/0.4/0.8/1.0.jsonl`
- `rgb_generation_0.0/0.4/0.8/1.0.jsonl`
- `rgb_score_0.0/0.4/0.8.json`
- `rgb_manual_review.csv`
- `rgb_review_summary.json`
- `rgb_rejection_manifest.json`
- `rgb_rejection_review.csv`
- `rgb_rejection_summary.json`
- `rgb_noise_analysis.json`
