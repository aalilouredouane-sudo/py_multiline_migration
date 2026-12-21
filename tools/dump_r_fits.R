# Dump the calibration results stored in an R multiline run (full_run_data.RData)
# into flat CSV files, so the Python tests can compare against them without R.
#
# Usage: Rscript dump_r_fits.R <path/to/full_run_data.RData> <output_dir>
#
# Writes:
#   frequency.csv      peril-level frequency inputs and fitted distribution
#   lob_frequency.csv  per-LoB frequency after miss-factor thinning
#   severity_fits.csv  every fitted severity model per LoB (long format)

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("Usage: Rscript dump_r_fits.R <RData> <output_dir>")
rdata_path <- args[1]
output_dir <- args[2]
dir.create(output_dir, showWarnings = FALSE, recursive = TRUE)

run <- new.env()
suppressMessages(load(rdata_path, envir = run))

# Parameters of the hand-made S4 distribution objects are stored as attributes.
distribution_parameters <- function(obj) {
  attrs <- attributes(obj)
  attrs$class <- NULL
  attrs <- attrs[sapply(attrs, function(v) is.numeric(v) && length(v) == 1)]
  if (length(attrs) == 0) return(data.frame(parameter = character(0), value = numeric(0)))
  data.frame(parameter = names(attrs), value = unlist(attrs), row.names = NULL)
}

class_name <- function(obj) as.character(class(obj)[1])

# Peril-level frequency
fit <- run$I.Frequency$Scenarios$fit
freq_params <- distribution_parameters(run$freq_n)
frequency <- data.frame(
  distribution = class_name(run$freq_n),
  input_mean = as.numeric(fit$mean),
  input_variance = as.numeric(fit$var)
)
for (k in seq_len(nrow(freq_params))) frequency[[freq_params$parameter[k]]] <- freq_params$value[k]
write.csv(frequency, file.path(output_dir, "frequency.csv"), row.names = FALSE)

# Per-LoB results (scenario LoBs only: custom LoBs have no fitted models)
lob_frequency_rows <- list()
severity_rows <- list()
for (lob in run$I.Severity$Scenarios$LoBs) {
  lob_freq <- distribution_parameters(lob$Freq$Freq)
  if (nrow(lob_freq) == 0) lob_freq <- data.frame(parameter = NA_character_, value = NA_real_)
  lob_frequency_rows[[length(lob_frequency_rows) + 1]] <- data.frame(
    lob = lob$LoB,
    distribution = class_name(lob$Freq$Freq),
    miss_factor = lob$Miss_factor,
    parameter = lob_freq$parameter,
    value = lob_freq$value
  )
  for (model in lob$fits) {
    params <- distribution_parameters(model$Sev)
    # Custom severities are percentile tables: no scalar parameter to dump
    if (nrow(params) == 0) params <- data.frame(parameter = NA_character_, value = NA_real_)
    severity_rows[[length(severity_rows) + 1]] <- data.frame(
      lob = lob$LoB,
      model = model$Display,
      severity_class = class_name(model$Sev),
      fitting_error = model$Error,
      chosen = class_name(model$Sev) == class_name(lob$Sev),
      parameter = params$parameter,
      value = params$value
    )
  }
}
if (length(lob_frequency_rows) > 0) {
  write.csv(do.call(rbind, lob_frequency_rows), file.path(output_dir, "lob_frequency.csv"), row.names = FALSE)
  write.csv(do.call(rbind, severity_rows), file.path(output_dir, "severity_fits.csv"), row.names = FALSE)
}
cat("Dumped", rdata_path, "->", output_dir, "\n")
