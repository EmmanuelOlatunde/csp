"""Service layer: one module per area of the domain.

Each function takes an open ``Session`` as its first argument, performs one
coherent operation and never commits. Import the module you need, e.g.::

    from timetabling.services import statistics
    statistics.count_students(session)
"""
