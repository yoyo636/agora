extends CharacterBody3D

@export var move_speed: float = 5.0
@export var jump_velocity: float = 4.5
@export var dash_speed: float = 15.0
@export var dash_duration: float = 0.2
@export var dash_cooldown: float = 1.0
@export var coyote_time: float = 0.15

var _gravity: float = ProjectSettings.get_setting("physics/3d/default_gravity", 9.8)
var _coyote: float = 0.0
var _dash_left: float = 0.0
var _dash_cd: float = 0.0
var _dash_dir: float = 1.0


func _physics_process(delta: float) -> void:
	if is_on_floor():
		_coyote = coyote_time
	else:
		_coyote = max(_coyote - delta, 0.0)
	_dash_cd = max(_dash_cd - delta, 0.0)

	var direction: float = Input.get_axis("move_left", "move_right")
	if direction != 0.0:
		_dash_dir = direction

	if Input.is_action_just_pressed("dash") and _dash_cd <= 0.0 and _dash_left <= 0.0:
		_dash_left = dash_duration
		_dash_cd = dash_cooldown
		velocity.x = _dash_dir * dash_speed
	elif _dash_left > 0.0:
		_dash_left = max(_dash_left - delta, 0.0)
		velocity.x = _dash_dir * dash_speed
	else:
		velocity.x = direction * move_speed

	if not is_on_floor():
		velocity.y -= _gravity * delta
	if Input.is_action_just_pressed("jump") and (is_on_floor() or _coyote > 0.0):
		velocity.y = jump_velocity
		_coyote = 0.0
	move_and_slide()
