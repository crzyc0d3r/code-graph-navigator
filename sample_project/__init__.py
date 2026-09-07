"""A deliberately small checkout app used to demonstrate code navigation.

It contains an interface-like base class with several implementations (one
imported under an alias, one inheriting transitively), a field whose name is
reused by unrelated local variables, two unrelated functions that share a
name, and a callback that is registered by reference and never called by
name.
"""
