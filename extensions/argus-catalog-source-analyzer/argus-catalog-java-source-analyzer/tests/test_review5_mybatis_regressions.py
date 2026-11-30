# SPDX-License-Identifier: Apache-2.0
"""5차 리뷰 회귀 — MyBatis 분석기.

C57 @Insert…SELECT 의 소스 테이블은 R(XML 매퍼의 _resolve_access 와 같은 규칙),
C58 FQN 어노테이션(@org.apache.ibatis.annotations.Select) 인식,
C60 XML 정규식 폴백에서 ``DELETE FROM t`` 의 t 가 R 로 남지 않음(W 가 R 을 덮어씀).
"""

from java_source_analyzer.mybatis.annotation_analyzer import MyBatisAnnotationAnalyzer
from java_source_analyzer.mybatis.xml_analyzer import MyBatisXmlAnalyzer

_SRC = '''
package a;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
@Mapper
public interface M {
  @Insert("INSERT INTO archive_orders SELECT * FROM orders")
  void archive();
  @org.apache.ibatis.annotations.Select("SELECT * FROM users")
  void q();
}
'''

# import 없이 FQN 만 쓴 매퍼
_SRC_FQN_ONLY = '''
package a;
public interface N {
  @org.apache.ibatis.annotations.Delete("DELETE FROM sessions WHERE id = #{id}")
  void purge(long id);
}
'''


def _rows(result):
    return {(m.table_name, m.access_type, m.annotation) for m in result.mappings}


class TestInsertSelectSourceAccess:
    def test_ast_source_table_is_read(self):
        rows = _rows(MyBatisAnnotationAnalyzer().analyze_ast(_SRC, "M.java"))
        assert ("archive_orders", "W", "@Insert") in rows
        assert ("orders", "R", "@Insert") in rows
        assert ("orders", "W", "@Insert") not in rows

    def test_regex_source_table_is_read(self):
        rows = _rows(MyBatisAnnotationAnalyzer().analyze_regex(_SRC, "M.java"))
        assert ("archive_orders", "W", "@Insert") in rows
        assert ("orders", "R", "@Insert") in rows


class TestFqnAnnotation:
    def test_ast_recognizes_fqn_select(self):
        rows = _rows(MyBatisAnnotationAnalyzer().analyze_ast(_SRC, "M.java"))
        assert ("users", "R", "@Select") in rows

    def test_regex_recognizes_fqn_select(self):
        rows = _rows(MyBatisAnnotationAnalyzer().analyze_regex(_SRC, "M.java"))
        assert ("users", "R", "@Select") in rows

    def test_fqn_only_without_import(self):
        a = MyBatisAnnotationAnalyzer()
        assert ("sessions", "W", "@Delete") in _rows(a.analyze_ast(_SRC_FQN_ONLY, "N.java"))
        assert ("sessions", "W", "@Delete") in _rows(a.analyze_regex(_SRC_FQN_ONLY, "N.java"))


class TestXmlRegexFallback:
    def test_delete_from_table_is_write(self):
        refs = MyBatisXmlAnalyzer()._extract_tables_regex("DELETE FROM audit_log WHERE id = ?", "delete")
        assert refs == [("audit_log", "W")]

    def test_write_overrides_read_keeps_order(self):
        sql = "INSERT INTO t_dst SELECT * FROM t_src JOIN t_dim ON 1=1; DELETE FROM t_src"
        refs = MyBatisXmlAnalyzer()._extract_tables_regex(sql, "insert")
        assert refs == [("t_src", "W"), ("t_dim", "R"), ("t_dst", "W")]
