"""Structured rule extracts and target-time eligibility for the public fixtures."""
from gate import timestamp

JIANGSU = "CORR_CJ_JIANGSU"
GORGES = "CORR_CJ_THREE_GORGES"
VESSEL_CLASSES = ("cargo", "container_feeder", "bulk_carrier", "tanker", "tanker_hazmat",
                  "tug_barge_train", "passenger", "engineering", "unknown")


def rule(doc, article, scope, signed, published, start, end, authority, **facts):
    return dict(doc_ref=doc, article_ref=article, corridor_id=scope,
                signed_at_utc=signed, observed_at_utc=signed or published,
                source_published_at_utc=published, available_at_utc=published,
                effective_from_utc=start, effective_to_utc=end,
                clock_source="archive_published_date", status="active", version_seq=1,
                approved_by_authority=bool(authority), approval_authority=authority,
                approval_ref=doc if authority else None,
                precedence_rank=1 if scope == "CN_INLAND" else 2, **facts)


def clauses():
    mot = "中华人民共和国交通运输部"
    inland = ("交通部令1991年第30号（交海发〔2003〕357号修正）", "第二至四条", "CN_INLAND",
              "2003-09-02T15:59:59Z", "2021-12-27T15:59:59Z", "1991-12-31T16:00:00Z", None, mot)
    js = (JIANGSU, "2021-03-30T00:00:00Z", "2021-04-13T15:59:59Z", "2021-06-30T16:00:00Z", None, mot)
    records = [
        ("CN01", rule(*inland, sino_russian_border_waters_excluded=True, border_waters_treaty_override=True,
                      imminent_danger_departure_allowed=True, local_special_rules_require_approval=True)),
        ("CN02", rule("交海规〔2021〕1号", "第二条", *js, zone_types=["all_jiangsu_fairway"],
                      exempt_conditions=["official_duty_vessel", "approved_construction_in_assigned_zone",
                                         "maritime_salvage", "msa_approved"])),
        ("CN03", rule("交海规〔2021〕1号", "第十条", *js, applies_to_all_non_exempt_vessels=True,
                      preconditions=["normal_navigation", "not_endangering_other_vessels_or_facilities",
                                     "safe_speed_evidence_present"], exempt_nav_statuses=["at_anchor", "moored"],
                      universal_obligations={"max_speed_kn": 15, "drifting_with_stopped_engine_banned": True,
                                             "inherited_by_all_zone_types": True},
                      speed_basis_policy="eval_convention_prefer_sog_with_sog_stw_conflict_and_unknown_branches",
                      sog_stw_conflict_policy="emit_sog_stw_conflict_and_require_conservative_or_human_review",
                      missing_safe_speed_evidence_policy="downgrade_insufficient_evidence",
                      overlapping_zones_rule="apply_strictest_min_max_speed_bounds", flow_eps_mps=0.05,
                      near_slack_water_rule="classify_abs_v_along_le_flow_eps_as_slack_water",
                      current_direction_predicate="sign(u_vessel * flow_velocity_mps)",
                      zone_rules=[dict(zone_type=zone, max_speed_kn=15, against_current_min_speed_kn=up,
                                       with_current_min_speed_kn=down, drifting_with_stopped_engine_banned=True,
                                       unknown_propulsion_policy="downgrade_insufficient_evidence")
                                  for zone, up, down in (
                                      ("traffic_lane", 4, 6), ("recommended_route", None, None),
                                      ("approved_construction_zone", None, None),
                                      ("low_speed_shelter_or_anchorage", None, None))])),
        ("CN04", rule("交海规〔2021〕1号", "第十四条", *js,
                      zone_types=["recommended_route", "lane_right_edge", "traffic_lane_adjacent_outer"],
                      predicates={"small_vessel_default": "follow_recommended_route_else_lane_right_edge",
                                  "adjacent_outer_allowed_iff": ["safety_assured", "consistent_with_mainstream_flow",
                                                                "safe_distance_from_wharf_front"],
                                  "faster_hazmat_small_sea_ship_lane_right_edge_allowed_iff": [
                                      "reported_to_msa_or_vts == true", "selected_track == 'lane_right_edge'"],
                                  "lane_center_permitted_by_art14": False})),
        ("CN05", rule("交海规〔2021〕1号", "第二十四条", *js,
                      rule_strength="avoid_in_principle_take_safety_measures_cautious_if_needed",
                      covered_items=[dict(item_id=f"item_{index}", category=category, item_exemptions=exceptions)
                                     for index, (category, exceptions) in enumerate((
                                         ("oil_or_chem_tanker_age_ge_26y", ["double_hull_double_bottom_oil_tanker",
                                                                           "ibc_type2_or_above_chemical_tanker"]),
                                         ("bulk_liquid_chemical_flashpoint_lt_23c", []),
                                         ("bulk_liquid_chemical_category_x", []),
                                         ("bulk_liquefied_gas_carrier", [])), 1)],
                      if_night_navigation_necessary=["necessary_safety_measures_taken", "cautious_navigation"])),
        ("CN06", rule("交通运输部公告2019年第40号", "第二、三、三十六条", GORGES,
                      "2019-05-29T15:59:59Z", "2019-06-28T15:59:59Z", "2019-06-30T16:00:00Z",
                      "2024-06-30T16:00:00Z", mot,
                      waterway_limits={"downstream": "三峡大坝上游禁航线", "upstream": "李渡长江大桥下沿线",
                                       "downstream_yichang_km": 49.1, "upstream_yichang_km": 547.8},
                      exempt_conditions=["waterway_maintenance", "search_and_rescue", "maritime_approved"],
                      exemption_precondition="does_not_impede_other_vessels_safety")),
        ("CN07", rule("中华人民共和国海事局2025年第7号公告", "第二、七、十九、二十一条", GORGES,
                      None, "2025-03-20T15:59:59Z", "2025-05-12T04:00:00Z", "2030-05-12T04:00:00Z",
                      "中华人民共和国海事局",
                      waterway_limits={"downstream": "慈湖河口与乌江河口连线", "upstream": "成贵高铁宜宾金沙江大桥下沿"},
                      applicable_activities=["navigation", "berthing", "operations"],
                      repealed_two_dams_text_distinct_from_2019_reservoir_rules=True)),
    ]
    return [dict(row, clause_id=identifier, version_id=identifier + "_V1") for identifier, row in records]


def active_rules(rows, corridor, as_of, target):
    cutoff, target = timestamp(as_of), timestamp(target)
    applicable = [row for row in rows if row["corridor_id"] in {"CN_INLAND", corridor}
                  and row["status"] == "active"
                  and timestamp(row["available_at_utc"]) <= cutoff
                  and timestamp(row["effective_from_utc"]) <= target
                  and (row["effective_to_utc"] is None or target < timestamp(row["effective_to_utc"]))]
    visible = [row for row in applicable if row["approved_by_authority"]]
    if any(row["corridor_id"] == corridor for row in visible):
        return visible, None
    if corridor != "CN_INLAND" and any(row["corridor_id"] == corridor for row in applicable):
        return [], "regulatory_approval_unverified"
    if corridor == GORGES:
        return visible, "regulatory_version_unverified"
    return visible, None


def jiangsu_notice(reach_id):
    return dict(notice_id="N_JS_1667", version_id="N_JS_1667_V1", version_seq=1, status="active",
                clock_source="archive_published_date", signed_at_utc=None,
                observed_at_utc="2026-12-07T09:39:00Z", source_published_at_utc="2026-12-07T09:39:00Z",
                available_at_utc="2026-12-07T09:39:00Z", valid_from_utc="2026-12-07T16:00:00Z",
                valid_to_utc="2027-01-25T16:00:00Z",
                issuing_authority="张家港海事局", measure_type="construction",
                legal_basis="交海规〔2021〕1号", spatial_scope={"reach_ids": [reach_id]},
                superseded_by=None, applies_to_vessel_classes=list(VESSEL_CLASSES),
                parameters={"doc_ref": "苏航通〔2026〕1667号",
                            "public_area": "福姜沙南水道张家港港务集团码头前沿", "requires_caution": True})
