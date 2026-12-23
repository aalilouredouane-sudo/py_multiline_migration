# R side of validation/parity/compare_calibration_with_r.py: runs the severity fitting functions of
# the R tool on a grid of scenarios and frequencies.
#
# Usage: Rscript r_eval_calibration.R <R functions folder> <work folder>
#
# Reads  <work>/cases.csv     id, frequency (Poisson / NegBin), lambda, r, p, threshold,
#                             rp1, loss1, rp2, loss2, pml (numbers in hexadecimal notation)
# Writes <work>/r_fits.csv    id, law, status (OK / ERROR), v1, v2, v3 (hexadecimal), message
#
# Numbers are exchanged in hexadecimal so that R and Python start from the same doubles.

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("Usage: Rscript r_eval_calibration.R <R functions folder> <work folder>")
functions_dir <- args[1]
work_dir <- args[2]

suppressMessages({
  source(file.path(functions_dir, "0-DistributionS4.R"))
  source(file.path(functions_dir, "2-fit_scenarios_poisson.R"))
  source(file.path(functions_dir, "2-fit_scenarios_negbin.R"))
})

hex <- function(x) ifelse(is.na(x), "NA", ifelse(is.infinite(x), ifelse(x > 0, "Inf", "-Inf"), sprintf("%a", x)))
num <- function(x) as.numeric(x)

cases <- read.csv(file.path(work_dir, "cases.csv"), colClasses = "character")
rows <- vector("list", nrow(cases) * 4)
k <- 0
started <- Sys.time()
for (i in seq_len(nrow(cases))) {
  case <- cases[i, ]
  threshold <- num(case$threshold)
  pml <- num(case$pml)
  tab <- data.frame(Return.Period = c(num(case$rp1), num(case$rp2)), Amount = c(num(case$loss1), num(case$loss2)))
  tab <- cbind(id = 1:2, Scenario.Title = paste("s", 1:2, sep = ""), tab, "Confidence.Level" = 1)
  tab$OEP <- 1 - 1 / tab[, "Return.Period"]
  if (case$frequency == "Poisson") {
    freq <- new("Poisson", mean = num(case$lambda))
    fits <- list(
      "Lognormal" = function() fit.scenariosOEP.FPoisson.LogNormal(tab, threshold, freq),
      "Weibull" = function() fit.scenariosOEP.FPoisson.Weibull(tab, threshold, freq),
      "Pareto Right Truncated" = function() fit.scenariosOEP.FPoisson.ParetoRT(tab, threshold, pml, freq),
      "Generalized Pareto" = function() fit.scenariosOEP.FPoisson.GPareto(tab, threshold, freq))
  } else {
    freq <- new("NegBin", r = c(r = num(case$r)), p = c(p = num(case$p)))
    fits <- list(
      "Lognormal" = function() fit.scenariosOEP.BinNeg.LogNormal(tab, threshold, freq),
      "Weibull" = function() fit.scenariosOEP.BinNeg.Weibull(tab, threshold, freq),
      "Pareto Right Truncated" = function() fit.scenariosOEP.BinNeg.ParetoRT(tab, threshold, pml, freq),
      "Generalized Pareto" = function() fit.scenariosOEP.BinNeg.GPareto(tab, threshold, freq))
  }
  for (law in names(fits)) {
    k <- k + 1
    fit <- suppressWarnings(try(fits[[law]](), silent = TRUE))
    if (inherits(fit, "try-error")) {
      rows[[k]] <- data.frame(id = case$id, law = law, status = "ERROR", v1 = "", v2 = "", v3 = "",
                              message = gsub("[\r\n]+", " ", trimws(as.character(fit))))
    } else {
      fit <- as.numeric(fit)
      v <- c(fit, rep(NA, 3 - length(fit)))
      rows[[k]] <- data.frame(id = case$id, law = law, status = "OK", v1 = hex(v[1]), v2 = hex(v[2]),
                              v3 = if (length(fit) >= 3) hex(v[3]) else "", message = "")
    }
  }
  if (i %% 200 == 0) cat(sprintf("  R: %d / %d cases (%.0f s)\n", i, nrow(cases), as.numeric(Sys.time() - started, units = "secs")))
}
write.csv(do.call(rbind, rows), file.path(work_dir, "r_fits.csv"), row.names = FALSE)
cat("R fits written:", k, "\n")
