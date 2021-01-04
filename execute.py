#!/usr/bin/python3

# Author: Ron Haber
# Date 2.1.2021
# This script will execute the two relevant scripts for the purposes of the docker file

import os
import datetime

analysis_script = 'python3 /scripts/stock_analysis.py -d /Stock_Docs/ -g 1' # since this will execute the analysis
tech_analysis_script = 'python3 /scripts/analyse_stock_prices.py -d /Stock_Docs/'
industry_script = 'python3 /scripts/sort_by_industry.py -d /Stock_Docs/'

with open('/Stock_Docs/logs.txt', 'w') as log_file:
    log_file.write('Beginning stock analysis at ' +  str(datetime.datetime.now()) + '\n')
# os.system(analysis_script)
with open('/Stock_Docs/logs.txt', 'a') as log_file:
    log_file.write('Stock information collected at ' +  str(datetime.datetime.now()) + '\n')
os.system(tech_analysis_script)
with open('/Stock_Docs/logs.txt', 'a') as log_file:
    log_file.write('Tech Analysis performed at ' + str(datetime.datetime.now()) + '\n')
os.system(industry_script)
with open('/Stock_Docs/logs.txt', 'a') as log_file:
    log_file.write('Stocks sorted into industries at ' + str(datetime.datetime.now()) + '\n')

