"""DIN-SQL: schema linking, query classification, class-specific SQL generation and self-correction."""
import json

from prompts import baseline_prompts as BP

from .base import BaselineBase, strip_fence


class DinSQL(BaselineBase):
    method = "dinsql"
    max_correction_rounds = 1

    def run(self, query):
        k, md, cat = self.key, self.metadoc, self._catalog()
        schema_sys, classify_sys, gen_sys, correct_sys = BP.dinsql_prompts(k, md, cat, self.row_level,
                                                                           self.adapt.get("sql_idioms", False))

        schema = self._json(schema_sys, f"Question:\n{query}\n\nReturn JSON only.",
                            {"relevant_tables": ["COHORT_TABLE"], "relevant_columns": [], "join_keys": [k], "date_columns": [],
                             "candidate_values": [], "notes": "fallback"}, "schema_linking")
        cls = self._json(classify_sys, (f"Question:\n{query}\n\nSchema linking:\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
                                        "Return JSON only."),
                         {"query_class": "NON_NESTED", "tables_to_use": ["COHORT_TABLE"], "sub_questions": [], "reason": "fallback"},
                         "classify")
        qclass = cls.get("query_class", "NON_NESTED")
        ctx = (f"Question:\n{query}\n\nSchema linking output:\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
               f"Classification/decomposition output:\n{json.dumps(cls, ensure_ascii=False, indent=2)}\n\n")
        sql = strip_fence(self._text(gen_sys.get(qclass, gen_sys["NON_NESTED"]), ctx + "Generate SQL now.", "generate"), "sql")
        trace = {"query_class": qclass, "sqls": [sql], "errors": []}
        for attempt in range(self.max_correction_rounds + 1):
            try:
                return self._sql(sql), trace
            except Exception as e:
                trace["errors"].append(str(e)[:1500])
                if attempt < self.max_correction_rounds:
                    sql = strip_fence(self._text(correct_sys, ctx + f"Previous SQL:\n{sql}\n\nExecution error:\n{e}\n\n"
                                                  "Return corrected SQL only.", "self_correct", attempt=attempt), "sql")
                    trace["sqls"].append(sql)
        return None, trace
