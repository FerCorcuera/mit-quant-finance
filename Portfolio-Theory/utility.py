def optimal_capital_allocation(
    r_p: float,
    r_f: float,
    sigma_p: float,
    A: float,
) -> float:
    """
    Find the optimal allocation on the risky portfolio given:
    - r_p: the expected return on the risky portfolio
    - r_f: the risk free rate
    - sigma_p: standard deviation of the risky portfolio
    - A: Risk adversion parameter
    """

    sharpe_ratio = (r_p - r_f) / sigma_p
    scaling_factor = A * sigma_p
    optimal_y = sharpe_ratio / (scaling_factor)

    return optimal_y


def optimal_risk_allocation(
    r_p: float,
    r_f: float,
    sigma_p: float,
    A: float,
) -> float:
    sharpe_ratio = (r_p - r_f) / sigma_p
    optimal_sigma_c = sharpe_ratio / A

    return optimal_sigma_c


r_f = 0.02
r_p = 0.1
sigma_p = 0.22
A = 4
optimal_y = optimal_capital_allocation(r_p, r_f, sigma_p, A)
optimal_sigma_c = optimal_risk_allocation(r_p, r_f, sigma_p, A)
print(f"The optimal propotfion on the risky asset is: {optimal_y:.2%}")
print(f"Risk on the portflio with the optimal allocation: {sigma_p * optimal_y:.2%}")

print(f"The optimal risk on the risky portfolio: {optimal_sigma_c:.2%}")
print(
    f"The proportion on the risky portfolio given the optimal risk: {optimal_sigma_c / sigma_p:.2%}"
)
