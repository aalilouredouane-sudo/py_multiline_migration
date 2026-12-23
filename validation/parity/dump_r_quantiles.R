# Freeze R's quantile(type = 4), used by R for every simulated AEP / OEP curve
# (3-random_loss_generator.R), for the test of the Python port (SIM-005).
#
# Usage: Rscript dump_r_quantiles.R <output folder>
# Writes: samples.csv (sample, index, value) and quantiles.csv (sample, probability, quantile),
# numbers in hexadecimal notation (exact doubles).

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1) stop("Usage: Rscript dump_r_quantiles.R <output folder>")
set.seed(1)
samples <- list(
  small = c(0, 0, 0, 5, 1, 3),
  integers = as.numeric(1:10),
  mostly_zero = c(rep(0, 995), 1:5),
  ties = c(1, 1, 2, 2, 2, 3),
  single = 7,
  lognormal = rlnorm(1000, 14, 1.5),
  oep_like = c(rep(0, 9500), rlnorm(500, 15, 1)),
  two = c(3, 1)
)
rps <- c(2, 3, 5, 10, 50, 100, 200, 250, 1000, 2000)
probabilities <- c(0, 1e-9, 0.1, 0.25, 0.5, 1 - 1 / rps, 0.999, 1 - 1e-12, 1)
fmt <- function(x) sprintf("%a", x)
sample_rows <- do.call(rbind, lapply(names(samples), function(name)
  data.frame(sample = name, index = seq_along(samples[[name]]), value = fmt(samples[[name]]))))
quantile_rows <- do.call(rbind, lapply(names(samples), function(name)
  data.frame(sample = name, probability = fmt(probabilities),
             quantile = fmt(unname(quantile(samples[[name]], probabilities, type = 4))))))
write.csv(sample_rows, file.path(args[1], "samples.csv"), row.names = FALSE)
write.csv(quantile_rows, file.path(args[1], "quantiles.csv"), row.names = FALSE)
cat("Written", nrow(quantile_rows), "quantiles\n")
