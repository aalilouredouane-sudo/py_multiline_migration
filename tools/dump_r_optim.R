# Freeze reference results of R's optim() (Nelder-Mead) for the test of the Python port
# (tests/test_calibration.py, CAL-001). The test functions are written identically in the test.
#
# Usage: Rscript dump_r_optim.R <output csv>
# Writes: case, abstol, x (hexadecimal values separated by ;), value, evaluations, convergence
# The calibration uses abstol = 1e-10; the cases with abstol -Inf (R's default) check the
# relative stopping rule, which the absolute one would hide when the minimum is 0.

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1) stop("Usage: Rscript dump_r_optim.R <output csv>")

cases <- list(
  rosenbrock = list(function(x) 100 * (x[2] - x[1]^2)^2 + (1 - x[1])^2, c(-1.2, 1)),
  one_dimension = list(function(x) (exp(x[1]) - 0.7)^2 + 3, 0),
  infinite_region = list(function(x) if (x[1] < 0) Inf else (x[1] - 2)^2 + (x[2] + 1)^4, c(1, 1)),
  three_dimensions = list(function(x) sum((x - c(1, 2, 3))^2 * c(1, 10, 100)) + sin(x[1]), c(0, 0, 0)),
  shrink = list(function(x) abs(x[1]) + abs(x[2] - 1) * 3, c(5, -4)),
  zero_start = list(function(x) (x[1] - 0.3)^2 + (x[2] + 0.2)^2 + 1, c(0, 0)),
  multi_modal = list(function(x) sum(sin(3 * x) + x^2 / 10), c(4, -3, 2, 7)),
  evaluation_limit = list(function(x) sum((x - 1:8)^2 * (1:8)^3), rep(0, 8)),
  zero_minimum = list(function(x) (x[1] - 0.3)^2 + (x[2] + 0.2)^2, c(0, 0), -Inf),
  rosenbrock_default = list(function(x) 100 * (x[2] - x[1]^2)^2 + (1 - x[1])^2, c(-1.2, 1), -Inf),
  zero_at_start = list(function(x) (x[1] - x[2])^2 + abs(x[1] + x[2]) / 4, c(0, 0), -Inf)
)
rows <- lapply(names(cases), function(name) {
  case <- cases[[name]]
  abstol <- if (length(case) > 2) case[[3]] else 1e-10
  o <- suppressWarnings(optim(case[[2]], case[[1]], control = list(abstol = abstol)))
  data.frame(case = name, abstol = format(abstol), x = paste(sprintf("%a", o$par), collapse = ";"), value = sprintf("%a", o$value),
             evaluations = o$counts[["function"]], convergence = o$convergence)
})
write.csv(do.call(rbind, rows), args[1], row.names = FALSE)
cat("Written", args[1], "\n")
