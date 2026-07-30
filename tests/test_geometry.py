from ai_gel.core.schemas import EngineeringJobRequest

def test_job_contract():
    job=EngineeringJobRequest(name='cube', source='cube(10);')
    assert job.engine == 'openscad'
