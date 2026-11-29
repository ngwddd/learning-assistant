"""Independent checks for a small set of documented reference exercises."""

def passing_scores(scores):
    """Reference program for the project-owned Python exercise."""
    return [score for score in scores if score >= 60]


def check_python_results(results):
    datasets = ([58, 72, 45, 90, 60], [], [59, 60, 61], [60, 60])
    expected = [passing_scores(scores) for scores in datasets]
    return {"status": "pass" if results == expected else "fail", "expected": expected,
            "assurance": "reference_outputs", "detail": "实际运行仓库自带的参考函数。提交的是输出，无法证明学习者程序已执行。"}


def check_alternating_proof(steps):
    """Check the identifiable steps of the odd/even subsequence proof."""
    limits = {"odd_limit": -1, "even_limit": 1}
    checks = {key: type(steps.get(key)) is int and steps[key] == value for key, value in limits.items()}
    checks["bounded"] = steps.get("bounded_by_one") is True
    checks["rule"] = steps.get("rule") == "same_limit_for_all_subsequences_if_convergent"
    checks["conclusion"] = steps.get("conclusion") == "diverges"
    return {"status": "pass" if all(checks.values()) else "fail", "checks": checks,
            "assurance": "structured_proof_steps",
            "detail": "核对奇数项、偶数项与子列定理的用法。有限枚举候选极限无法完成此证明。"}
