FROM apache/airflow:3.2.2-python3.12

COPY requirements.txt /tmp/reporting-requirements.txt
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/reporting-requirements.txt
