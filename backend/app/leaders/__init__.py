"""Leader-device management: who may command the robot and through which target.

A *leader* is a command source (the phone PWA, the KER teleop arm). Leaders are
separate from ``HardwareProvider`` implementations, which observe the robot —
a leader never touches hardware directly. It only reaches a robot target
through :class:`app.leaders.manager.LeaderManager`, which enforces the
routing table and exclusive target ownership.
"""
