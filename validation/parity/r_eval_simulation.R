# R side of validation/parity/compare_simulation_with_r.py: runs the simulation of the R tool
# (multiline_losses of 3-random_loss_generatorfunctions.R, unchanged) on every case and
# summarises its annual AEP / OEP.
#
# Usage: Rscript r_eval_simulation.R <R functions folder> <work folder> <years>
# Reads  <work>/cases.csv  (case, frequency class, mean, r, p)
#        <work>/lobs.csv   (case, lob, class, threshold, p1, p2, pml, miss factor; hexadecimal)
#        <work>/custom.csv (case, lob, percentile, loss; hexadecimal)
#        <work>/correlations.csv (case, lob, other lob, value; hexadecimal)
#        <work>/levels.csv (case, curve, column, level; hexadecimal): losses at which the
#                          number of years reaching them is counted
# Writes <work>/r_levels.csv (case, curve, column, level, years reaching it)
#        <work>/r_quantiles.csv (case, curve, column, rp, quantile type 4)
#        <work>/r_moments.csv (case, column, mean AEP, sd AEP, events, mean / variance of the
#                              number of events per year)
#        <work>/r_correlations.csv (case, lob, other lob, simulated correlation of the variates)

suppressMessages({library(data.table); library(dplyr)})
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("Usage: Rscript r_eval_simulation.R <R functions> <work folder> <years>")
functions <- args[1]; work <- args[2]; years <- as.numeric(args[3])
source(file.path(functions, "0-DistributionS4.R"))
source(file.path(functions, "3-random_loss_generatorfunctions.R"))

hex <- function(x) as.numeric(x)
read <- function(name) read.csv(file.path(work, name), stringsAsFactors = FALSE, colClasses = "character")
fmt <- function(x) sprintf("%a", x)
cases <- read("cases.csv"); lobs <- read("lobs.csv"); custom <- read("custom.csv")
correlations <- read("correlations.csv"); levels <- read("levels.csv")
rps <- c(5, 10, 20, 50, 100, 200, 250, 500, 1000)

global_output <<- file.path(work, "r_run")
dir.create(file.path(global_output, "Central", "Outputs", "3.Reporting"), recursive = TRUE, showWarnings = FALSE)

severity <- function(row) {
  switch(row$class,
    lnorm = new("lnorm", threshold = hex(row$threshold), meanlog = hex(row$p1), sdlog = hex(row$p2)),
    Weibull = new("Weibull", threshold = hex(row$threshold), shape = hex(row$p1), scale = hex(row$p2)),
    GPareto = new("GPareto", threshold = hex(row$threshold), ksi = hex(row$p1), sigma = hex(row$p2)),
    RTPareto = new("RTPareto", threshold = hex(row$threshold), PML = hex(row$pml), alpha = hex(row$p1)),
    Custom = {
      t <- custom[custom$case == row$case & custom$lob == row$lob, ]
      new("Custom", fit = cbind(Percentile = hex(t$percentile), Loss = hex(t$loss)))
    })
}

out_levels <- list(); out_quantiles <- list(); out_moments <- list(); out_correlations <- list()
for (case_index in seq_along(cases$case)) {
  case <- cases$case[case_index]
  case_id <- sprintf("case%02d", case_index)
  started <- Sys.time()
  info <- cases[cases$case == case, ]
  freq_n <- if (info$class == "Poisson") new("Poisson", mean = hex(info$mean)) else
    new("NegBin", r = c(r = hex(info$r)), p = c(p = hex(info$p)))
  case_lobs <- lobs[lobs$case == case, ]
  names <- case_lobs$lob
  sev_n <- lapply(seq_len(nrow(case_lobs)), function(i) severity(case_lobs[i, ]))
  names(sev_n) <- names
  pairs <- correlations[correlations$case == case, ]
  correl_matrix <- matrix(0, length(names), length(names), dimnames = list(names, names))
  for (i in seq_len(nrow(pairs))) correl_matrix[pairs$lob[i], pairs$other[i]] <- hex(pairs$value[i])
  correl_matrix <- as.data.frame(correl_matrix)
  PML <- hex(case_lobs$pml); missfactor <- hex(case_lobs$miss_factor)

  set.seed(2027)
  main <- list(Entity.name = "TEST", Target.year = 2027, MM_name = case_id)
  result <- multiline_losses(years, freq_n, sev_n, correl_matrix, PML, missfactor, "Central", main)
  yelt <- as.data.table(result[[1]])
  columns <- c("Total_Loss", names)
  aep <- yelt[, lapply(.SD, sum), by = Year, .SDcols = columns]
  oep <- yelt[, lapply(.SD, max), by = Year, .SDcols = columns]
  counts <- tabulate(yelt$Year, nbins = years)
  for (curve in c("AEP", "OEP")) {
    table <- if (curve == "AEP") aep else oep
    for (column in columns) {
      values <- c(table[[column]], rep(0, years - nrow(table)))
      wanted <- levels[levels$case == case & levels$curve == curve & levels$column == column, ]
      reached <- vapply(hex(wanted$level), function(x) sum(values >= x), numeric(1))
      out_levels[[length(out_levels) + 1]] <- data.frame(case = case, curve = curve, column = column,
                                                         level = wanted$level, reached = reached)
      out_quantiles[[length(out_quantiles) + 1]] <- data.frame(case = case, curve = curve, column = column,
        rp = rps, quantile = fmt(unname(quantile(values, 1 - 1 / rps, type = 4))))
      if (curve == "AEP") out_moments[[length(out_moments) + 1]] <- data.frame(case = case, column = column,
        mean = fmt(mean(values)), sd = fmt(sd(values)), events = nrow(yelt), mean_events = fmt(mean(counts)),
        variance_events = fmt(var(counts)))
    }
  }
  check <- list.files(file.path(global_output, "Central", "Outputs", "3.Reporting"),
                      pattern = paste0(" - ", case_id, " - MM-Severities"), full.names = TRUE)
  simulated <- as.matrix(read.csv(check, row.names = 1, check.names = FALSE))
  for (a in rownames(simulated)) for (b in colnames(simulated))
    out_correlations[[length(out_correlations) + 1]] <- data.frame(case = case, lob = a, other = b,
                                                                   value = fmt(simulated[a, b]))
  cat(sprintf("  R: %s, %d events (%.0f s)\n", case, nrow(yelt), as.numeric(Sys.time() - started, units = "secs")))
}
write.csv(do.call(rbind, out_levels), file.path(work, "r_levels.csv"), row.names = FALSE)
write.csv(do.call(rbind, out_quantiles), file.path(work, "r_quantiles.csv"), row.names = FALSE)
write.csv(do.call(rbind, out_moments), file.path(work, "r_moments.csv"), row.names = FALSE)
write.csv(do.call(rbind, out_correlations), file.path(work, "r_correlations.csv"), row.names = FALSE)
cat("R simulations written\n")
