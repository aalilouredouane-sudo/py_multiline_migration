# Freeze reference results of the R downsizing, catfile and STEC (phase 5 tests).
#
# 1. A small synthetic simulation (20,000 years, 2,000 catfile years, 3 LoBs, events
#    with no loss, ties at 0) goes through the downsizing code of
#    3-random_loss_generator.R, copied verbatim below (it is top-level code in the R
#    tool), and through create_STEC_AEP_OEP_per_lob (3-random_loss_generatorfunctions.R,
#    sourced unchanged).
# 2. create_STEC_AEP_OEP_per_lob on the ReMetrica catfile of every R test run.
#
# Usage: Rscript dump_r_downsizing.R <R functions folder> <R test runs folder> <tests/data/r_reference>
# Numbers in hexadecimal notation (exact doubles) for the synthetic case.

suppressMessages({library(data.table); library(dplyr)})
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("Usage: Rscript dump_r_downsizing.R <R functions> <R test runs> <reference folder>")
source(file.path(args[1], "0-DistributionS4.R"))
source(file.path(args[1], "3-random_loss_generatorfunctions.R"))
fmt <- function(x) sprintf("%a", x)
out <- file.path(args[3], "downsizing")
dir.create(out, showWarnings = FALSE, recursive = TRUE)

# ---------------------------------------------------------------- 1. synthetic simulation
set.seed(1)
n <- 20000
I.Main <- list(CF_target_size = 2000, eventIDmin = 1001)
counts <- rpois(n, 0.3)
years <- rep.int(1:n, times = counts)
events <- length(years)
losses <- matrix(rlnorm(events * 3, 14, 1.2), events, 3) * matrix(rbinom(events * 3, 1, 0.6), events, 3)
colnames(losses) <- c("Hull", "Cargo", "Liability")
res_stock <- data.frame(Year = years, EventID = 1:events, losses)
res_stock$Total_Loss <- rowSums(res_stock[, c("Hull", "Cargo", "Liability")])
Lobs <- c("Total_Loss", "Hull", "Cargo", "Liability")
res_CF2_raw <- get_AEP_OEP(res_stock, Lobs, 0, n, 1, NULL)
total_trials_incr <- n
RP <- c(2,3,5,7,10,11,13,14,17,20,25,33,50,100,111,125,143,167,200,250,333,500,1000,2000,10000)

# ---- verbatim from 3-random_loss_generator.R (downsizing step), file writes removed ----
l_order<-order(res_CF2_raw[[1]][,"AEP"])
l_order<-l_order[seq(from=0,to=total_trials_incr,by=total_trials_incr/I.Main$CF_target_size)]
l_dwnzd<-cbind(full_sim_years=sort(l_order),dwnzd_sim_years=1:I.Main$CF_target_size)
res_CF_tmp <- res_CF2_raw[[1]]
res_CF_dwnzd<-res_CF_tmp [l_dwnzd[,"full_sim_years"],]
tmp<-data.frame(RP=as.character(RP),Total_Loss_AEP=quantile(res_CF2_raw[[1]][,"AEP"],(1-1/RP),type=4)/1e6,Total_Loss_dwnzd_AEP=quantile(res_CF_dwnzd$AEP,(1-1/RP),type=4)/1e6,stringsAsFactors=FALSE)
tmp<-rbind(tmp,data.frame(RP="PP_mean",Total_Loss_AEP=mean(res_CF2_raw[[1]][,"AEP"])/1e6,Total_Loss_dwnzd_AEP=mean(res_CF_dwnzd$AEP)/1e6))
tmp<-rbind(tmp,data.frame(RP="PP_sd",Total_Loss_AEP=sd(res_CF2_raw[[1]][,"AEP"])/1e6,Total_Loss_dwnzd_AEP=sd(res_CF_dwnzd$AEP)/1e6))
backtest_downsg <- tmp
tmp_year<-res_CF_dwnzd$Year
tmp_year<-res_stock$Year %in% tmp_year
tmp_col<-setdiff(colnames(res_stock),"Total_Loss")
res_CF_dwnzd<-res_stock[tmp_year,tmp_col]
res_CF_dwnzd<-cbind(Model_ID=paste("Local_MM_v.",1,sep=""),res_CF_dwnzd)
tmp_year<-l_dwnzd[,"full_sim_years"] %in% res_CF_dwnzd$Year
l_dwnzd<-l_dwnzd[tmp_year,"dwnzd_sim_years"]
tmp_year<-table(res_CF_dwnzd$Year)
tmp_year<-rep.int(l_dwnzd,times=as.numeric(tmp_year))
res_CF_dwnzd$Year<-tmp_year
tmp_col<-setdiff(colnames(res_CF_dwnzd),c("Model_ID","Year","EventID"))
tmp_year<-rowSums(res_CF_dwnzd[,tmp_col,drop=FALSE])>0
res_CF_dwnzd<-res_CF_dwnzd[tmp_year,]
res_CF_dwnzd$EventID<-1:nrow(res_CF_dwnzd)
res_CF_dwnzd$EventID<-I.Main$eventIDmin+res_CF_dwnzd$EventID -1
# ---- end of verbatim code ----

stec <- create_STEC_AEP_OEP_per_lob(res_CF_dwnzd)   # R uses 50,000 years whatever CF_target_size

write.csv(data.frame(Year = res_stock$Year, EventID = res_stock$EventID, Hull = fmt(res_stock$Hull),
                     Cargo = fmt(res_stock$Cargo), Liability = fmt(res_stock$Liability)),
          file.path(out, "simulation.csv"), row.names = FALSE)
write.csv(data.frame(Model_ID = res_CF_dwnzd$Model_ID, Year = res_CF_dwnzd$Year, EventID = res_CF_dwnzd$EventID,
                     Hull = fmt(res_CF_dwnzd$Hull), Cargo = fmt(res_CF_dwnzd$Cargo),
                     Liability = fmt(res_CF_dwnzd$Liability)), file.path(out, "r_catfile.csv"), row.names = FALSE)
write.csv(data.frame(RP = backtest_downsg$RP, full = fmt(backtest_downsg$Total_Loss_AEP),
                     catfile = fmt(backtest_downsg$Total_Loss_dwnzd_AEP)),
          file.path(out, "r_downsizing_check.csv"), row.names = FALSE)
write.csv(data.frame(statistic = rep(rownames(stec$table_stec), ncol(stec$table_stec)),
                     column = rep(colnames(stec$table_stec), each = nrow(stec$table_stec)),
                     value = fmt(as.vector(stec$table_stec))), file.path(out, "r_stec_50000.csv"), row.names = FALSE)
cat("Synthetic case:", events, "simulated events,", nrow(res_CF_dwnzd), "catfile events\n")

# ---------------------------------------------------------------- 2. STEC of the R test runs
for (catfile in list.files(args[2], pattern = "\\.csv$", recursive = TRUE, full.names = TRUE)) {
  if (!grepl("/Remetrica/", catfile)) next
  parts <- strsplit(catfile, "/")[[1]]
  case <- parts[length(parts) - 7]; peril <- parts[length(parts) - 5]
  res_CF_dwnzd <- read.csv(catfile, check.names = FALSE, stringsAsFactors = FALSE)
  stec <- create_STEC_AEP_OEP_per_lob(res_CF_dwnzd)
  table <- stec$table_stec
  target <- file.path(args[3], case, peril)
  write.csv(data.frame(statistic = rep(rownames(table), ncol(table)), column = rep(colnames(table), each = nrow(table)),
                       value = fmt(as.vector(table))), file.path(target, "stec.csv"), row.names = FALSE)
  curves <- stec$table_AEP_OEP
  write.csv(data.frame(RP = curves[, "RP"], apply(curves[, -1, drop = FALSE], 2, fmt), check.names = FALSE),
            file.path(target, "catfile_aep_oep.csv"), row.names = FALSE)
  cat(case, peril, "STEC Total:", table["STEC", "Total"], "\n")
}
