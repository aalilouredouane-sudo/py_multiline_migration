# Evaluate the distribution functions of the legacy R tool (0-DistributionS4.R) on a
# fixed grid of cases, so the Python tests can compare against R without running R.
#
# Usage: Rscript dump_r_distributions.R <path/to/0-DistributionS4.R> <output_dir>
# (1-generalfunctions.R is read from the same folder.)
#
# Writes (17 significant digits, English format):
#   severity.csv   case, law, parameters, function (quantile, cdf, mean, variance,
#                  liability parameters), input, value
#   frequency.csv  case, distribution, function (pgf, inverse_pgf), input, value
#   oep.csv        frequency case x severity case: OEP_builder loss at return periods,
#                  get.RP.fct return period at losses

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("Usage: Rscript dump_r_distributions.R <0-DistributionS4.R> <output_dir>")
suppressMessages(library(methods))
source(args[1])
source(file.path(dirname(args[1]), "1-generalfunctions.R"))  # OEP_builder (functions only)
output_dir <- args[2]
dir.create(output_dir, showWarnings = FALSE, recursive = TRUE)

fmt <- function(x) ifelse(is.na(x), "NA", sprintf("%.17g", x))

severities <- list(
  lnorm_fitted   = new("lnorm", threshold = 1e6, meanlog = 15.4021477760888, sdlog = 1.47929800208553),
  lnorm_standard = new("lnorm", threshold = 0, meanlog = 0, sdlog = 0.5),
  lnorm_wide     = new("lnorm", threshold = 5e5, meanlog = 14, sdlog = 3),
  weibull_heavy  = new("Weibull", threshold = 1e6, shape = 0.5, scale = 5e6),
  weibull_light  = new("Weibull", threshold = 0, shape = 1.5, scale = 1),
  weibull_small  = new("Weibull", threshold = 2e5, shape = 0.3, scale = 1e5),
  gpd_bounded    = new("GPareto", threshold = 5e5, ksi = -0.534, sigma = 12.4e6),
  gpd_heavy      = new("GPareto", threshold = 1e6, ksi = 0.4, sigma = 3e6),
  gpd_exponential = new("GPareto", threshold = 0, ksi = 0, sigma = 1),
  gpd_very_heavy = new("GPareto", threshold = 1e6, ksi = 0.8, sigma = 1e6),
  rtp_light      = new("RTPareto", threshold = 1e6, PML = 1e8, alpha = 0.7),
  rtp_steep      = new("RTPareto", threshold = 1e6, PML = 2e8, alpha = 1.5),
  rtp_alpha1     = new("RTPareto", threshold = 1, PML = 100, alpha = 1),
  rtp_alpha2     = new("RTPareto", threshold = 1, PML = 100, alpha = 2),
  rtp_alpha3     = new("RTPareto", threshold = 1, PML = 100, alpha = 3),
  custom_table   = new("Custom", fit = cbind(Percentile = seq(0, 1, by = 0.1),
                                             Loss = c(2e5, 3e5, 5e5, 8e5, 1.2e6, 2e6, 3.5e6, 6e6, 1e7, 2e7, 5e7)))
)
probabilities <- c(0, 1e-6, 0.001, 0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 0.999, 0.999999, 1)

class_parameters <- function(sev) {
  if (is(sev, "Custom")) return(c())
  params <- get.parameter(sev, type = "class")
  setNames(as.numeric(params), sub("^.*\\.", "", names(params)))
}

severity_rows <- list()
add <- function(case, law, fn, input, value) {
  severity_rows[[length(severity_rows) + 1]] <<- data.frame(
    case = case, law = law, "function" = fn, input = input, value = fmt(value), check.names = FALSE)
}
for (case in names(severities)) {
  sev <- severities[[case]]
  law <- class(sev)[1]
  params <- class_parameters(sev)
  for (name in names(params)) add(case, law, paste0("parameter:", name), NA, params[[name]])
  quantiles <- get.quantile(sev)(probabilities)
  for (k in seq_along(probabilities)) add(case, law, "quantile", fmt(probabilities[k]), quantiles[k])
  # cdf at the quantiles strictly inside the support and at a few points around it
  if (law == "Custom") {
    xs <- c(2e5, 4e5, 1.2e6, 1.5e6, 4.9e7)
  } else {
    xs <- quantiles[probabilities > 0 & probabilities < 1 & is.finite(quantiles)]
    xs <- xs[xs > params[["threshold"]]]
  }
  cdf <- get.cdf(sev)
  for (x in xs) add(case, law, "cdf", fmt(x), cdf(x))
  if (law != "Custom") {
    add(case, law, "mean", NA, get.mean(sev))
    add(case, law, "variance", NA, get.var(sev))
    liability <- get.parameter(sev, type = "liability")
    for (name in names(liability)) add(case, law, paste0("liability:", name), NA, liability[[name]])
  }
}
write.csv(do.call(rbind, severity_rows), file.path(output_dir, "severity.csv"), row.names = FALSE)

# Frequency: NegBin r / p from the method of moments of the R tool (fit.MME.nbinom).
# Named values as in 2-fit_frequency_functions.R (new("NegBin", r = param["r"], ...)):
# OEP_builder reads the parameters as "r.r" and "p.p".
negbin <- function(mean, variance) {
  p <- mean / variance
  new("NegBin", r = c(r = mean * p / (1 - p)), p = c(p = p))
}
frequencies <- list(
  poisson_lob = new("Poisson", mean = 0.025),
  poisson_high = new("Poisson", mean = 2),
  negbin_lob = negbin(0.04, 0.0566),
  negbin_high = negbin(3, 10)
)
frequency_rows <- list()
for (case in names(frequencies)) {
  freq <- frequencies[[case]]
  for (t in c(0, 0.3, 0.9, 0.999, 1)) frequency_rows[[length(frequency_rows) + 1]] <- data.frame(
    case = case, distribution = class(freq)[1], "function" = "pgf", input = fmt(t), value = fmt(get.fmgf(freq)(t)),
    check.names = FALSE)
  for (y in c(0.98, 0.99, 0.995, 0.999)) frequency_rows[[length(frequency_rows) + 1]] <- data.frame(
    case = case, distribution = class(freq)[1], "function" = "inverse_pgf", input = fmt(y),
    value = fmt(get.Inv.fmgf(freq)(y)), check.names = FALSE)
  params <- get.parameter(freq, type = "class")
  for (name in names(params)) frequency_rows[[length(frequency_rows) + 1]] <- data.frame(
    case = case, distribution = class(freq)[1], "function" = paste0("parameter:", sub("^.*\\.", "", name)),
    input = NA, value = fmt(params[[name]]), check.names = FALSE)
  liability <- get.parameter(freq, type = "liability")
  for (name in names(liability)) frequency_rows[[length(frequency_rows) + 1]] <- data.frame(
    case = case, distribution = class(freq)[1], "function" = paste0("liability:", sub("^.*\\.", "", name)),
    input = NA, value = fmt(liability[[name]]), check.names = FALSE)
}
write.csv(do.call(rbind, frequency_rows), file.path(output_dir, "frequency.csv"), row.names = FALSE)

# OEP: loss at return periods (OEP_builder of 1-generalfunctions.R, with the parameter
# names it expects) and return period of losses (get.RP.fct)
oep_rows <- list()
return_periods <- c(10, 50, 100, 200, 250, 1000)  # 10: below the smallest feasible RP of the LoB cases
for (fcase in names(frequencies)) {
  freq <- frequencies[[fcase]]
  for (scase in names(severities)) {
    sev <- severities[[scase]]
    losses <- suppressWarnings(OEP_builder(freq, sev, return_periods))
    for (k in seq_along(return_periods)) oep_rows[[length(oep_rows) + 1]] <- data.frame(
      frequency = fcase, severity = scase, "function" = "loss", input = fmt(return_periods[k]),
      value = fmt(unname(losses[k])), check.names = FALSE)
    finite <- losses[is.finite(losses)]
    if (class(sev)[1] != "Custom") {
      for (x in finite) oep_rows[[length(oep_rows) + 1]] <- data.frame(
        frequency = fcase, severity = scase, "function" = "return_period", input = fmt(x),
        value = fmt(get.RP.fct(freq, sev)(x)), check.names = FALSE)
    }
  }
}
write.csv(do.call(rbind, oep_rows), file.path(output_dir, "oep.csv"), row.names = FALSE)
cat("Distribution references written to", output_dir, "\n")
