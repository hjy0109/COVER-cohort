"""LLM2SQL: zero-shot text-to-SQL."""
from prompts import baseline_prompts as BP

from .base import BaselineBase, strip_fence


class LLM2SQL(BaselineBase):
    method = "llm2sql"

    def run(self, query):
        sys_ = BP.LLM2SQL_SYS_HEAD + BP.sql_rules(self.key, self.metadoc, self._catalog(), self.row_level, self.adapt.get("sql_idioms", False))
        sql = strip_fence(self._text(sys_, BP.LLM2SQL_USER.format(query=query), "generate"), "sql")
        try:
            return self._sql(sql), {"sql": sql}
        except Exception as e:
            return None, {"sql": sql, "error": str(e)[:1500]}
