"""Clinical-text path of COVER.

For a step routed to "text" the engine
  1. asks the LLM once for an evaluation plan: restated criterion, judging rubric, retrieval query, relevant report
     sources and the evidence time window relative to a cohort date column;
  2. links each (patient, anchor date) unit of the current cohort to that patient's reports inside the window;
  3. splits reports into chunks, embeds them (cached on disk) and keeps the top-k chunks per unit;
  4. asks the LLM to judge each unit (1/0) from the retrieved chunks.

With real data the embedding cache is derived from patient reports. Never publish it.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from prompts import cover_prompts as P
from .llm import LLMClient, parse_json, strip_think
from .runlog import RunLog


class EmbeddingStore:
    """Disk cache of chunk embeddings keyed by sha1(text). Shared across runs (deterministic)."""

    def __init__(self, cache_dir: Path, model_name: str, device: str, batch_size: int = 32):
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self._model = None
        self.lock = threading.Lock()
        self.vecs: dict[str, np.ndarray] = {}
        for f in sorted(self.dir.glob("shard_*.npz")):
            z = np.load(f, allow_pickle=False)
            for k, v in zip(z["keys"], z["vecs"]):
                self.vecs[str(k)] = v

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def ensure(self, texts: list[str], log: RunLog | None = None):
        todo = {}
        for t in texts:
            k = self.key(t)
            if k not in self.vecs and k not in todo:
                todo[k] = t
        if not todo:
            return
        model = self._load()
        keys = list(todo)
        step = 4096
        for s in range(0, len(keys), step):
            ks = keys[s:s + step]
            embs = model.encode([todo[k] for k in ks], batch_size=self.batch_size,
                                normalize_embeddings=True, show_progress_bar=False)
            embs = np.asarray(embs, dtype=np.float32)
            for k, v in zip(ks, embs):
                self.vecs[k] = v
            n = len(list(self.dir.glob("shard_*.npz")))
            np.savez(self.dir / f"shard_{n:05d}.npz", keys=np.array(ks), vecs=embs)
            if log:
                log.event("notes_progress", what="embedded_chunks", done=min(s + step, len(keys)), total=len(keys))

    def query(self, text: str) -> np.ndarray:
        model = self._load()
        v = model.encode([text], prompt_name="query", normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(v[0], dtype=np.float32)


def split_text(text: str, size: int, overlap: int) -> list[str]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    return RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap).split_text(text)


_JSON_TAG = re.compile(r"<JSON>\s*(\{.*?\})\s*(?:</JSON>|$)", re.DOTALL | re.IGNORECASE)


def parse_judgment(generated: str) -> tuple[str, str]:
    """Parse ONLY the model's generated text (never the prompt). Returns (answer, reason); answer in 1/0/X."""
    s = strip_think(generated)
    cands = _JSON_TAG.findall(s)
    objs = []
    for c in cands:
        try:
            objs.append(json.loads(c))
        except json.JSONDecodeError:
            continue
    if not objs:
        try:
            objs.append(parse_json(s))
        except ValueError:
            pass
    for obj in objs[:1]:
        ans = str(obj.get("answer", "")).strip().lower()
        reason = str(obj.get("reason", "")).strip()
        if ans in ("1", "0"):
            return ans, reason
        if ans.startswith(("y", "t")):
            return "1", reason
        if ans.startswith(("n", "f")):
            return "0", reason
        return "X", f"invalid answer value: {ans[:40]}"
    return "X", "no structured answer"


class NotesEngine:
    def __init__(self, llm: LLMClient, log: RunLog, sources: dict, cfg: dict, key_col: str,
                 embed_store: EmbeddingStore, run_dir: Path):
        """sources: name -> {"df": DataFrame[key, date_col, text_col], "date_col", "text_col", "label", "desc"}"""
        self.llm = llm
        self.log = log
        self.sources = sources
        self.cfg = cfg
        self.key = key_col
        self.emb = embed_store
        self.run_dir = Path(run_dir)

    def plan(self, step: str, query: str, cohort: pd.DataFrame, meta) -> dict:
        date_cols = [c for c in cohort.columns if pd.api.types.is_datetime64_any_dtype(cohort[c])]
        src_desc = "\n".join(f"- {n}: {s['desc']}" for n, s in self.sources.items())
        msgs = [{"role": "system", "content": P.NOTE_PLAN_SYS},
                {"role": "user", "content": P.NOTE_PLAN_USER.format(step=step, query=query, sources=src_desc,
                                                                     date_cols=", ".join(date_cols))}]
        res = self.llm.chat(msgs, max_tokens=2048, tag="note_plan", meta=meta)
        try:
            plan = parse_json(res.content)
        except ValueError:
            res = self.llm.chat(msgs + [{"role": "assistant", "content": res.content},
                                        {"role": "user", "content": "Return STRICT JSON only."}],
                                max_tokens=2048, tag="note_plan:retry", meta=meta)
            plan = parse_json(res.content)
        srcs = [s for s in (plan.get("sources") or []) if s in self.sources] or list(self.sources)
        anchor = plan.get("anchor_column")
        if anchor not in date_cols:
            if anchor is not None:
                self.log.event("warning", where="note_plan", msg=f"anchor column {anchor!r} not a cohort date column; window ignored", **meta)
            anchor = None
        def _int(x):
            try:
                return int(x)
            except (TypeError, ValueError):
                return None
        before, after = _int(plan.get("days_before")), _int(plan.get("days_after"))
        if anchor is None or before is None or after is None:
            anchor, before, after = None, None, None
        out = {"criterion": str(plan.get("criterion") or step), "rubric": str(plan.get("rubric") or ""),
               "retrieval_query": str(plan.get("retrieval_query") or step), "sources": srcs,
               "anchor": anchor, "days_before": before, "days_after": after}
        self.log.event("note_plan", plan=out, **meta)
        return out

    def _units_and_chunks(self, plan, cohort: pd.DataFrame):
        key, anchor = self.key, plan["anchor"]
        if anchor:
            units = cohort[[key, anchor]].drop_duplicates().copy()
            units[anchor] = pd.to_datetime(units[anchor], errors="coerce").dt.normalize()
        else:
            units = cohort[[key]].drop_duplicates().copy()
        units[key] = units[key].astype(str)
        size, ov = self.cfg.get("chunk_size", 1000), self.cfg.get("chunk_overlap", 100)
        pieces = []
        for name in plan["sources"]:
            s = self.sources[name]
            rep = s["df"]
            rep = rep[rep[key].isin(set(units[key]))]
            m = units.merge(rep, on=key, how="inner")
            if anchor:
                d = pd.to_datetime(m[s.get("window_col", s["date_col"])], errors="coerce").dt.normalize()
                lo = m[anchor] - pd.to_timedelta(plan["days_before"], unit="D")
                hi = m[anchor] + pd.to_timedelta(plan["days_after"], unit="D")
                m = m[(d >= lo) & (d <= hi)]
            for row in m.itertuples(index=False):
                r = row._asdict()
                text = str(r[s["text_col"]] or "").strip()
                if not text or text.lower() == "nan":
                    continue
                date = pd.to_datetime(r[s["date_col"]], errors="coerce")
                header = f"[{s['label']}] exam date: {date.date() if pd.notna(date) else 'unknown'}\n"
                for j, c in enumerate(split_text(text, size, ov)):
                    pieces.append({key: r[key], "anchor": r.get(anchor) if anchor else None,
                                   "chunk": header + c})
        chunks = pd.DataFrame(pieces, columns=[key, "anchor", "chunk"]).drop_duplicates()
        return units, chunks

    def _judge(self, plan, unit_key, context, meta):
        rubric = plan["rubric"]
        msgs = [{"role": "system", "content": P.NOTE_JUDGE_SYS},
                {"role": "user", "content": P.NOTE_JUDGE_USER.format(context=context, criterion=plan["criterion"],
                                                                     rubric=rubric)}]
        mt = self.cfg.get("judge_max_tokens", 256)
        res = self.llm.chat(msgs, max_tokens=mt, stop=["</JSON>"], tag="note_judge", meta={**meta, "unit": unit_key})
        ans, reason = parse_judgment(res.content)
        tries = 1
        if ans == "X":
            msgs2 = msgs + [{"role": "assistant", "content": res.content},
                            {"role": "user", "content": 'Answer again with exactly one block: <JSON>{"answer": "1" or "0", "reason": "..."}</JSON>'}]
            res = self.llm.chat(msgs2, max_tokens=mt, stop=["</JSON>"], tag="note_judge:retry",
                                meta={**meta, "unit": unit_key})
            ans, reason = parse_judgment(res.content)
            tries = 2
        return ans, reason, tries

    def run_step(self, step: str, query: str, cohort: pd.DataFrame, meta) -> tuple[pd.DataFrame, dict]:
        key = self.key
        plan = self.plan(step, query, cohort, meta)
        units, chunks = self._units_and_chunks(plan, cohort)
        self.log.event("notes_progress", what="evidence_linked", units=len(units), chunks=len(chunks),
                       units_with_evidence=int(chunks[[key, "anchor"]].drop_duplicates().shape[0]) if len(chunks) else 0, **meta)
        self.emb.ensure(chunks["chunk"].tolist(), self.log)
        qv = self.emb.query(plan["retrieval_query"])
        k = self.cfg.get("top_k", 2)
        anchor = plan["anchor"]
        groups = {}
        for (pid, anc), g in chunks.groupby([key, "anchor"], dropna=False, sort=False):
            texts = g["chunk"].tolist()
            if len(texts) > k:
                sims = np.array([self.emb.vecs[self.emb.key(t)] for t in texts]) @ qv
                order = np.argsort(-sims, kind="stable")[:k]
                texts = [texts[i] for i in order]
            groups[(pid, None if anchor is None else anc)] = texts

        rows = []
        lock = threading.Lock()

        def work(u):
            pid = u[0]
            anc = u[1] if anchor else None
            ukey = f"{pid}|{anc}"
            texts = groups.get((pid, anc if anchor else None), [])
            if not texts:
                return {key: pid, "anchor": anc, "answer": "0", "reason": "no report in the evidence window",
                        "n_snippets": 0, "tries": 0}
            ans, reason, tries = self._judge(plan, ukey, "\n\n".join(texts), meta)
            return {key: pid, "anchor": anc, "answer": ans, "reason": reason, "n_snippets": len(texts), "tries": tries}

        unit_list = list(units.itertuples(index=False, name=None))
        if anchor:
            unit_list = [(str(a), b if pd.notna(b) else None) for a, b in unit_list]
        else:
            unit_list = [(str(a[0]), None) for a in unit_list]
        workers = self.cfg.get("workers", 16)
        with ThreadPoolExecutor(workers) as ex:
            futs = [ex.submit(work, u) for u in unit_list]
            for n, f in enumerate(as_completed(futs), 1):
                r = f.result()
                with lock:
                    rows.append(r)
                if n % 1000 == 0:
                    self.log.event("notes_progress", what="judged", done=n, total=len(unit_list), **meta)
        res = pd.DataFrame(rows, columns=[key, "anchor", "answer", "reason", "n_snippets", "tries"])
        tag = f"{meta.get('stage')}_{meta.get('qid')}_a{meta.get('l2_attempt')}_s{meta.get('step')}"
        res.to_csv(self.run_dir / f"notes_{tag}.csv", index=False, encoding="utf-8-sig")
        counts = res["answer"].value_counts().to_dict() if len(res) else {}
        self.log.event("notes_result", counts=counts, n_units=len(res),
                       n_no_evidence=int((res.get("n_snippets", pd.Series(dtype=int)) == 0).sum()) if len(res) else 0,
                       n_retried=int((res.get("tries", pd.Series(dtype=int)) == 2).sum()) if len(res) else 0, **meta)
        yes = res[res["answer"] == "1"]
        if anchor:
            ok = set(zip(yes[key].astype(str), yes["anchor"]))
            c = cohort.copy()
            a = pd.to_datetime(c[anchor], errors="coerce").dt.normalize()
            mask = [(str(p), (x if pd.notna(x) else None)) in ok for p, x in zip(c[key], a)]
            out = cohort[np.array(mask, dtype=bool)]
        else:
            out = cohort[cohort[key].astype(str).isin(set(yes[key].astype(str)))]
        window = None if not anchor else f"{anchor} -{plan['days_before']}d..+{plan['days_after']}d"
        rec = {"route": "text", "status": "ok", "criterion": plan["criterion"], "window": window,
               "answers": counts, "n_in": int(cohort[key].nunique()), "n_out": int(out[key].nunique()),
               "n_X_treated_as_0": int(counts.get("X", 0))}
        return out, rec
