# Evaluate the distribution functions of the legacy R tool on a list of requests written
# by validation/parity/compare_distributions_with_r.py.
#
# Usage: Rscript r_eval_distributions.R <R functions folder> <work folder>
#
# <R functions folder> holds 0-DistributionS4.R and 1-generalfunctions.R (functions only).
# <work folder> holds:
#   severity_cases.csv   case, r_class, threshold, meanlog, sdlog, shape, scale, ksi, sigma, PML, alpha, table
#   custom_tables.csv    table, percentile, loss
#   frequency_cases.csv  case, r_class, mean, r, p
#   requests.csv         id, kind (severity / frequency / oep), severity, frequency, function, input
# and receives r_values.csv: id, value (hexadecimal float, exact; NA, Inf, -Inf, or ERROR: message).
# Every number is exchanged in hexadecimal notation, so R and Python use exactly the same doubles.

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("Usage: Rscript r_eval_distributions.R <R functions folder> <work folder>")
suppressMessages(library(methods))
source(file.path(args[1], "0-DistributionS4.R"))
source(file.path(args[1], "1-generalfunctions.R"))
work <- args[2]

read <- function(name) read.csv(file.path(work, name), stringsAsFactors = FALSE, colClasses = "character")
num <- function(x) as.numeric(x)

tables <- read("custom_tables.csv")
severity_cases <- read("severity_cases.csv")
severities <- list()
for (k in seq_len(nrow(severity_cases))) {
  row <- severity_cases[k, ]
  severities[[row$case]] <- switch(row$r_class,
    lnorm = new("lnorm", threshold = num(row$threshold), meanlog = num(row$meanlog), sdlog = num(row$sdlog)),
    Weibull = new("Weibull", threshold = num(row$threshold), shape = num(row$shape), scale = num(row$scale)),
    GPareto = new("GPareto", threshold = num(row$threshold), ksi = num(row$ksi), sigma = num(row$sigma)),
    RTPareto = new("RTPareto", threshold = num(row$threshold), PML = num(row$PML), alpha = num(row$alpha)),
    Custom = {
      t <- tables[tables$table == row$table, ]
      new("Custom", fit = cbind(Percentile = num(t$percentile), Loss = num(t$loss)))
    })
}
frequency_cases <- read("frequency_cases.csv")
frequencies <- list()
for (k in seq_len(nrow(frequency_cases))) {
  row <- frequency_cases[k, ]
  # named values as in 2-fit_frequency_functions.R: OEP_builder reads "r.r" and "p.p"
  frequencies[[row$case]] <- if (row$r_class == "Poisson") new("Poisson", mean = num(row$mean)) else
    new("NegBin", r = c(r = num(row$r)), p = c(p = num(row$p)))
}

# exact transfer: hexadecimal floating-point notation in both directions (R reads "0x1.8p+1")
fmt <- function(x) {
  out <- sprintf("%a", x)
  out[is.infinite(x) & x > 0] <- "Inf"
  out[is.infinite(x) & x < 0] <- "-Inf"
  out[is.na(x)] <- "NA"
  out
}

requests <- read("requests.csv")
values <- rep("NA", nrow(requests))
groups <- split(seq_len(nrow(requests)), paste(requests$kind, requests$severity, requests$frequency, requests$`function`))
for (rows in groups) {
  first <- requests[rows[1], ]
  input <- num(requests$input[rows])
  result <- tryCatch(suppressWarnings({
    sev <- if (first$severity != "") severities[[first$severity]] else NULL
    freq <- if (first$frequency != "") frequencies[[first$frequency]] else NULL
    fn <- first$`function`
    if (first$kind == "severity") {
      if (fn == "quantile") get.quantile(sev)(input)
      else if (fn == "cdf") get.cdf(sev)(input)
      else if (fn == "mean") rep(get.mean(sev), length(rows))
      else if (fn == "variance") rep(get.var(sev), length(rows))
      else if (startsWith(fn, "liability:")) {
        params <- get.parameter(sev, type = "liability")
        rep(unname(params[[sub("^liability:", "", fn)]]), length(rows))
      } else stop("unknown function ", fn)
    } else if (first$kind == "frequency") {
      if (fn == "pgf") get.fmgf(freq)(input)
      else if (fn == "inverse_pgf") get.Inv.fmgf(freq)(input)
      else if (startsWith(fn, "liability:")) {
        params <- get.parameter(freq, type = "liability")
        names(params) <- sub("^Param\\.NB\\.([rp])\\.[rp]$", "Param.NB.\\1", names(params))
        value <- params[sub("^liability:", "", fn)]
        rep(if (is.na(value)) NA else unname(value), length(rows))
      } else stop("unknown function ", fn)
    } else {
      if (fn == "loss") unname(OEP_builder(freq, sev, input))
      else if (fn == "return_period") sapply(input, get.RP.fct(freq, sev))
      else stop("unknown function ", fn)
    }
  }), error = function(e) paste("ERROR:", conditionMessage(e)))
  values[rows] <- if (is.character(result)) result else fmt(as.numeric(result))
}
write.csv(data.frame(id = requests$id, value = values), file.path(work, "r_values.csv"), row.names = FALSE)
cat("R values written:", nrow(requests), "\n")
