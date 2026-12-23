import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from utils.topic.manager import TopicManager


class TestTopicTreeJson:
    def test_tree_to_json_format(self):
        """验证前端 JSON 输出格式"""
        entries = [
            {"name": "AI产品经理之路", "level": 1, "parent": None},
            {"name": "需求分析", "level": 2, "parent": "AI产品经理之路"},
        ]
        tree = TopicManager.build_topic_tree(entries)
        json_tree = TopicManager.tree_to_json(tree)

        assert isinstance(json_tree, list)
        assert json_tree[0]["name"] == "AI产品经理之路"
        assert json_tree[0]["level"] == 1
        assert json_tree[0]["parent"] is None
        assert isinstance(json_tree[0]["children"], list)
        assert json_tree[0]["children"][0]["name"] == "需求分析"
        assert json_tree[0]["children"][0]["parent"] == "AI产品经理之路"
        # 必须有这些字段
        for key in ("has_abstract", "abstract_file", "file_count"):
            assert key in json_tree[0]


class TestDeleteProtection:
    """删除保护集成测试"""

    def test_delete_l1_blocked_by_l2(self):
        tree = [
            {
                "name": "AI使用技巧和信息",
                "level": 1,
                "children": [
                    {"name": "工具链", "level": 2, "children": []},
                    {"name": "最佳实践", "level": 2, "children": []},
                ],
            }
        ]
        can, reason = TopicManager.can_delete_topic("AI使用技巧和信息", 1, tree)
        assert can is False
        assert "工具链" in reason
        assert "最佳实践" in reason

    def test_delete_l1_allowed_when_no_children(self):
        tree = [{"name": "AI使用技巧和信息", "level": 1, "children": []}]
        can, _ = TopicManager.can_delete_topic("AI使用技巧和信息", 1, tree)
        assert can is True

    def test_delete_l2_warns_cascade(self):
        tree = [
            {
                "name": "AI应用开发教程",
                "level": 1,
                "children": [
                    {
                        "name": "Agent 架构",
                        "level": 2,
                        "children": [
                            {"name": "MCP", "level": 3, "children": []},
                        ],
                    }
                ],
            }
        ]
        can, reason = TopicManager.can_delete_topic("Agent 架构", 2, tree)
        assert can is True  # 二级可以删
        assert "MCP" in reason  # 但会警告级联


class TestAbstractMutualExclusion:
    """综述互斥集成测试"""

    def test_mutual_exclusion_l1_vs_l2(self):
        tree = [
            {
                "name": "AI产品经理之路",
                "level": 1,
                "has_abstract": False,  # 一级没综述
                "children": [
                    {"name": "需求分析", "level": 2, "has_abstract": True, "children": []},  # 二级有
                    {"name": "竞品分析", "level": 2, "has_abstract": False, "children": []},
                ],
            }
        ]
        # 一级不能再设综述
        can, reason = TopicManager.can_generate_abstract("AI产品经理之路", tree)
        assert can is False

        # 竞品分析可以设综述（其他二级有也不影响）
        can2, _ = TopicManager.can_generate_abstract("竞品分析", tree)
        assert can2 is True


class TestFolderLevelDetermination:
    """文件夹层级判定"""

    @pytest.mark.parametrize(
        "parent,expected",
        [
            ("Notes/AI产品经理之路", 2),
            ("Notes/AI产品经理之路/需求分析", 3),
            ("Notes/AI产品经理之路/需求分析/细节", -1),
            ("Notes", 1),
        ],
    )
    def test_level_determination(self, tmp_path, parent, expected):
        p = tmp_path / parent
        p.mkdir(parents=True)
        level = TopicManager.determine_folder_level(str(p), str(tmp_path))
        assert level == expected
