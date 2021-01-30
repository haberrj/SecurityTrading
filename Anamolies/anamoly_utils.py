#!/usr/bin/python3
# Author: Ron Haber
# Date: 30.1.2021
# This script will hold user functions to facilitate checking for anamolies

import os, sys
import csv, json
import pandas as pd

def GetCompanies(company_csv):
    df = pd.read_csv(company_csv)
    companies = list(df["Symbol"])
    return companies

def GetCompanyInfoFromJson(stock_info_direc, company):
    new_direc = stock_info_direc + company + '/'
    stats_json = new_direc + company + "_stats.json"
    with open(stats_json, 'r') as info_json:
        data = json.load(info_json)
    return data
