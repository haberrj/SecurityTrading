FROM python:3-alpine

LABEL maintainer="Ron Haber"

RUN mkdir /Stock_Docs && mkdir /scripts

ADD Stocks /scripts/
ADD Industries /scripts/
ADD Technical /scripts/
COPY execute.py /scripts
COPY requirements.txt /scripts

WORKDIR /scripts/

RUN pip3 install --no-cache-dir -r requirements.txt

CMD ["python3", "./execute.py"]