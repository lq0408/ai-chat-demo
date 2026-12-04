"""第 11 周作品 3 端到端验证脚本：直接测试 loader -> executor -> report 全链路。"""

from ai_chat_demo.analysis.executor import execute
from ai_chat_demo.analysis.loader import build_profile, load_dataset
from ai_chat_demo.analysis.report import generate_report
from ai_chat_demo.llm_client import Llmclient


def main() -> None:
    df = load_dataset("test_sales.csv")
    profile = build_profile(df)
    print("=== 数据画像 ===")
    print(profile)

    llm = Llmclient()
    questions = [
        "各地区的总销售额是多少？按从高到低排序。",
        "哪种商品的销售额占比最高？占总销售额的百分比是多少？",
    ]

    for q in questions:
        print("\n" + "=" * 60)
        print(f"提问：{q}")
        exec_res = execute(q, profile, df, llm)
        print(f"成功：{exec_res['success']}（尝试 {exec_res['attempts']} 次）")
        print(f"生成代码：\n{exec_res['code']}")
        if not exec_res["success"]:
            print(f"错误：{exec_res['error']}")
            continue

        print(f"原始计算结果：\n{exec_res['result_text']}")
        report = generate_report(q, profile, exec_res["code"], exec_res["result_text"], llm)
        print(f"\n--- AI 分析报告 ---\n{report}")


if __name__ == "__main__":
    main()