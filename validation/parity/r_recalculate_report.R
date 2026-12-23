# Stand-in for the manual step of the R AoC: the user opens the N-1 Result Report in Excel and saves
# it, so that the formulas of its sheet Input_parameters (VLOOKUP of each parameter in the sheet
# Raw data) hold values, which the AoC then reads (0-main_inputs.R). A Result Report written by R
# and never opened in Excel has these formulas without values. This script writes the values the
# formulas compute (the Raw data rows from "Application version" to "Cat-file target size") in the
# sheet Input_parameters of the given file (a copy: validation/parity/compare_yoy_with_r.py).
#   Rscript validation/parity/r_recalculate_report.R <Result_Report.xlsx>
library(openxlsx)
args <- commandArgs(trailingOnly = TRUE)
path <- args[1]
raw <- read.xlsx(path, sheet = "Raw data")[, 1:2]
last <- which(raw$label == "Cat-file target size")[1]
params <- data.frame(PARAMETER = raw$label[1:last], VALUE = as.character(raw$value[1:last]),
                     stringsAsFactors = FALSE)
wb <- loadWorkbook(path)
deleteData(wb, sheet = "Input_parameters", cols = 1:2, rows = 1:1000, gridExpand = TRUE)
writeData(wb, sheet = "Input_parameters", params, startRow = 1, startCol = 1)
saveWorkbook(wb, path, overwrite = TRUE)
cat("Input_parameters:", nrow(params), "values\n")
