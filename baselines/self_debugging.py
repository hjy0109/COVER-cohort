"""Self-Debugging: SQL generation with question explanation, SQL explanation and feedback turns."""
import json

from prompts import baseline_prompts as BP

from .base import BaselineBase, strip_fence


class SelfDebugging(BaselineBase):
    method = "selfdebug"
    max_debug_turns = 2
    def _sys(self):
        return BP.selfdebug_prompts(self.key, self.metadoc, self._catalog(), self.row_level, self.adapt.get("sql_idioms", False))

    def _exec_summary(self, sql):
        try:
            df = self._sql(sql)
            prev = "(empty result)" if len(df) == 0 else df.head(2).to_string(index=False)
            return {"ok": True, "row_count": len(df), "columns": list(df.columns), "preview": prev, "error": None, "df": df}
        except Exception as e:
            return {"ok": False, "row_count": None, "columns": [], "preview": "", "error": str(e), "df": None}

    def run(self, query):
        initial, qexp_sys, sqlexp_sys, fb_sys = self._sys()
        sql = strip_fence(self._text(initial, f"Question:\n{query}\n\nGenerate SQL now.", "initial"), "sql")
        history = []
        for turn in range(self.max_debug_turns + 1):
            qdef = {"expected_num_columns": 1, "expected_output_description": self.key,
                    "question_explanation": f"The question likely returns 1 column, `{self.key}`."}
            qexp = self._json(qexp_sys, f"Question:\n{query}\n\nReturn JSON only.", qdef, "question_explain", turn=turn)
            ex = self._exec_summary(sql)
            sdef = {"execution_summary": "Unable to explain execution.", "returned_num_columns": 0,
                    "returned_output_description": "", "sql_explanation": "The SQL execution could not be analyzed."}
            sexp = self._json(sqlexp_sys, (f"[SQL]\n{sql}\n\n[Execution Success]\n{ex['ok']}\n\n[Execution Error]\n{ex['error']}\n\n"
                                           f"[Row Count]\n{ex['row_count']}\n\n[Columns]\n{ex['columns']}\n\n"
                                           f"[Preview (first up to 2 rows)]\n{ex['preview']}\n\nReturn JSON only."),
                              sdef, "sql_explain", turn=turn)
            fdef = {"is_correct": False, "feedback": "Fallback: unable to assess correctness, revise conservatively.",
                    "revised_sql": sql}
            fb = self._json(fb_sys, (f"[Question]\n{query}\n\n[Question Explanation]\n{json.dumps(qexp, ensure_ascii=False, indent=2)}\n\n"
                                     f"[Current SQL]\n{sql}\n\n[SQL Explanation]\n{json.dumps(sexp, ensure_ascii=False, indent=2)}\n\n"
                                     "Return JSON only."), fdef, "feedback", turn=turn)
            new_sql = strip_fence(str(fb.get("revised_sql", sql)), "sql")
            history.append({"turn": turn + 1, "sql": sql, "is_correct": bool(fb.get("is_correct", False)),
                            "feedback": str(fb.get("feedback", ""))[:500]})
            if bool(fb.get("is_correct", False)):
                return ex["df"], {"final_sql": sql, "history": history, "error": ex["error"]}
            if new_sql.strip() == sql.strip():
                sql = new_sql
                break
            sql = new_sql
        ex = self._exec_summary(sql)
        return ex["df"], {"final_sql": sql, "history": history, "error": ex["error"]}
