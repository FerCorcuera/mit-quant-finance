import numpy as np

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
