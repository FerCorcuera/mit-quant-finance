import matplotlib.pyplot as plt
import numpy as np


def calc_decomposed_std(w_1, w_2, sigma_1, sigma_2, corr) -> int:
    var_p = (
        (w_1**2) * (sigma_1**2)
        + (w_2**2) * (sigma_2**2)
        + 2 * w_1 * w_2 * corr * sigma_1 * sigma_2
    )
    std_p = var_p**0.5

    return std_p


def calc_optimal_risky_portfolio(
    expected_return_1: int,
    expected_return_2: int,
    sigma_1: int,
    sigma_2: int,
    risk_free_rate: int,
    cov: int,
) -> np.ndarray:
    R_1 = expected_return_1 - risk_free_rate
    R_2 = expected_return_2 - risk_free_rate

    nominator = R_1 * sigma_2**2 - R_2 * cov
    denominator = R_1 * sigma_2**2 + R_2 * sigma_1**2 - (R_1 + R_2) * cov
    optimal_w_1 = nominator / denominator

    return optimal_w_1


weights = np.array([0.20, 0.30, 0.50])

cov_matrix = np.array([[26.25, 8.91, 5.52], [8.91, 15.98, 12.16], [5.52, 12.16, 9.38]])

weight_matrix = np.outer(weights, weights)

weighted_cov_matrix = weight_matrix * cov_matrix

portfolio_variance = weighted_cov_matrix.sum()
portfolio_std = np.sqrt(portfolio_variance)

print(weighted_cov_matrix)
print(portfolio_variance, portfolio_std)

portfolio_variance = weights.T @ cov_matrix @ weights
print(portfolio_variance)


# 7.3) Concept check
# The universe of available securities includes two risky stock funds, A and B, and T-bills.
# The data for the universe are as follows


A_expected_return = 0.1
B_expected_return = 0.3

A_std = 0.2
B_std = 0.6

A = 1

risk_free_rate = 0.05

corr = -0.2
cov = corr * (A_std * B_std)

w_A = np.linspace(0, 1, 200)
w_B = 1 - w_A

feasable_std = calc_decomposed_std(w_A, w_B, A_std, B_std, corr)
feasable_expected_returns = w_A * A_expected_return + w_B * B_expected_return

optimal_w_A = calc_optimal_risky_portfolio(
    A_expected_return, B_expected_return, A_std, B_std, risk_free_rate, cov
)

optimal_w_B = 1 - optimal_w_A
optimal_expected_return = (
    A_expected_return * optimal_w_A + B_expected_return * optimal_w_B
)
optimal_std = calc_decomposed_std(optimal_w_A, optimal_w_B, A_std, B_std, corr)

print(optimal_w_A, optimal_expected_return, optimal_std)

sharpe_ratio = (optimal_expected_return - risk_free_rate) / optimal_std

optimal_y = sharpe_ratio / (A * optimal_std)

portfolio_expected_return = risk_free_rate + optimal_y * (
    optimal_expected_return - risk_free_rate
)

portfolio_std = optimal_y * optimal_std

plt.plot(feasable_std, feasable_expected_returns)
plt.scatter(
    optimal_std,
    optimal_expected_return,
    color="red",
    s=60,
    zorder=5,
    label="Optimal point",
)

plt.scatter(
    portfolio_std,
    portfolio_expected_return,
    color="blue",
    s=60,
    zorder=5,
    label="Optimal total portfolio point",
)

plt.axline((0, risk_free_rate), slope=sharpe_ratio, color="green", linestyle="--")
plt.title("Optimal risky and complete portfolio")
plt.xlabel("Standard Deviation")
plt.ylabel("Expected return")

plt.grid(alpha=0.2)
plt.legend()

plt.show()


final_w_A = optimal_y * optimal_w_A
final_w_B = optimal_y * optimal_w_B

final_w_rf = 1 - optimal_y

print(f"Fund A: {final_w_A:.2%}")

print(f"Fund B: {final_w_B:.2%}")

print(f"T-bills: {final_w_rf:.2%}")
