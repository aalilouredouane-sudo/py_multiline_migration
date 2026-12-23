# Figures of every step of an R AoC run (validation/parity/compare_yoy_with_r.py):
#   Rscript validation/parity/r_dump_aoc_steps.R <R output folder of the peril> <out.csv> <simulated years> <R N-1 output folder>
# For the R N-1 run ("N-1 run", Central of the N-1 output folder), Step0..Step7 and Central: inputs read back from Raw data (number of LoBs, frequency mean and
# variance, sum of the miss factors, chosen laws), the published total mean, AEP 200 and STEC, and the
# standard errors of these figures from the catfile of the step (sheet Catfile): mean: sd of the
# annual total / sqrt(n); AEP 200: sqrt(p (1 - p) / n) / density of the annual total at its quantile
# (density from the quantiles at exceedance probabilities p / 1.25 and p x 1.25); STEC: both combined.
library(openxlsx)
args <- commandArgs(trailingOnly = TRUE)
folder <- args[1]; out <- args[2]; n <- as.numeric(args[3]); previous <- args[4]
p <- 1 / 200
rows <- list()
for (step in c("N-1 run", paste0("Step", 0:7), "Central")) {
  base <- if (step == "N-1 run") file.path(previous, "Central") else file.path(folder, step)
  path <- Sys.glob(file.path(base, "Outputs/3.Reporting/*Result_Report.xlsx"))[1]
  raw <- read.xlsx(path, sheet = "Raw data")[, 1:2]
  get <- function(label) raw$value[match(label, raw$label)]
  years <- as.numeric(get("Cat-file target size"))
  cat_file <- read.xlsx(path, sheet = "Catfile")
  lobs <- setdiff(names(cat_file), c("Model_ID", "Year", "EventID"))
  annual <- numeric(years)
  totals <- tapply(rowSums(as.matrix(cat_file[, lobs, drop = FALSE])), cat_file$Year, sum)
  annual[as.integer(names(totals))] <- totals
  exceed <- function(q) quantile(annual, 1 - q, type = 1, names = FALSE)
  density <- (p * 1.25 - p / 1.25) / (exceed(p / 1.25) - exceed(p * 1.25))
  se_mean <- sd(annual) / sqrt(n)
  se_aep <- sqrt(p * (1 - p) / n) / density
  laws <- raw$value[grepl("^Choosen Severity Scenario Model for ", raw$label)]
  mf <- as.numeric(raw$value[grepl("^Missfactor_", raw$label)])
  rows[[step]] <- data.frame(step = step, target_year = get("Target Year"), lobs = length(mf),
                             frequency_mean = as.numeric(get("Average scenario mean")),
                             frequency_variance = as.numeric(get("Scenario Variance")),
                             miss_factor_sum = sum(mf), laws = paste(laws, collapse = " "),
                             mean = as.numeric(get("Total_Mean")), aep_200 = as.numeric(get("Total_AEP 200")),
                             stec = as.numeric(get("Total_STEC")), se_mean = se_mean, se_aep_200 = se_aep,
                             se_stec = sqrt(se_mean^2 + se_aep^2))
}
write.csv(do.call(rbind, rows), out, row.names = FALSE)
